"""AKOS bridge: detection order, compatibility probe, fallback, fail-closed.

A stub `bin/akos` stands in for AKOS so these run without it; the last case
uses a real AKOS when AKOS_HOME is set."""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import KIT  # noqa: E402
sys.path.insert(0, str(KIT / "lab"))
import akos_bridge  # noqa: E402
import evidence as lab_evidence  # noqa: E402
import scan as scan_cli  # noqa: E402

STUB = """#!/bin/sh
echo "$@" >> "$(dirname "$0")/calls.log"
case "$1 $2" in
  "rules contract") {contract} ;;
  "check-config "*) exit {check} ;;
  "rules run") {run} ;;
esac
"""
CONTRACT_OK = """echo '{"akos_version": "9.9.9", "rule_contract": 1, "rule_roots": true}'"""
CONTRACT_EVIDENCE = """echo '{"akos_version": "9.9.9", "rule_contract": 1, "rule_roots": true, "evidence_contract": 1}'"""
RUN_OK = """echo '{"status": "ok", "summary": {"rules_discovered": 5, "rules_executed": 5, "findings": 0, "errors": 0}, "findings": [], "errors": []}'"""


class BridgeCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.project = self.tmp / "project"
        self.project.mkdir()
        (self.project / "a.css").write_text(".a { transition: all 1s; }\n")
        env = {k: v for k, v in os.environ.items() if k != "AKOS_HOME"}
        env["PATH"] = "/usr/bin:/bin"  # no `akos` on PATH unless a test puts one there
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def stub(self, contract=CONTRACT_OK, run=RUN_OK, check=0) -> Path:
        home = self.tmp / "akos"
        (home / "bin").mkdir(parents=True, exist_ok=True)
        akos = home / "bin" / "akos"
        akos.write_text(STUB.format(contract=contract, run=run, check=check))
        akos.chmod(0o755)
        return home

    def calls(self, home) -> list:
        log = home / "bin" / "calls.log"
        return log.read_text().splitlines() if log.exists() else []

    def cli(self, *args) -> tuple:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = scan_cli.main([str(self.project), "--format", "json", *args])
        return code, out.getvalue(), err.getvalue()

    def test_compatible_akos_runs_the_kit_through_akos(self):
        home = self.stub()
        code, out, _ = self.cli("--akos-home", str(home))
        self.assertEqual(code, 0)
        result = json.loads(out)
        self.assertEqual((result["mode"], result["akos_version"]), ("akos", "9.9.9"))
        run_call = next(c for c in self.calls(home) if c.startswith("rules run"))
        self.assertIn(f"--rules-root {KIT} --domain design --format json", run_call)

    def test_lookup_order_flag_then_env_then_path(self):
        flag, env_home = self.stub(), self.tmp / "env-akos"
        shutil.copytree(flag, env_home)
        os.environ["AKOS_HOME"] = str(env_home)
        self.assertEqual(akos_bridge.locate(str(flag)), flag)
        self.assertEqual(akos_bridge.locate(None), env_home)
        del os.environ["AKOS_HOME"]
        os.environ["PATH"] = f"{flag / 'bin'}:/usr/bin:/bin"
        self.assertEqual(akos_bridge.locate(None), flag)

    def test_akos_without_contract_subcommand_falls_back_to_standalone(self):
        home = self.stub(contract="echo 'Usage: akos rules <list|run|explain>' >&2; exit 1")
        code, out, err = self.cli("--akos-home", str(home))
        self.assertEqual(json.loads(out)["mode"], "standalone")
        self.assertIn("Nothing was installed", err)
        self.assertEqual(code, 0)

    def test_an_akos_that_fails_to_start_is_named_not_called_missing(self):
        home = self.stub(contract="echo 'AKOS requires Python 3.10 or newer.' >&2; exit 1")
        code, out, err = self.cli("--akos-home", str(home), "--mode", "akos")
        self.assertEqual((code, out), (1, ""))
        self.assertIn(f"AKOS at {home} is not usable: `akos rules contract` exited 1: AKOS requires Python 3.10", err)
        code, out, err = self.cli("--akos-home", str(home))
        self.assertEqual(json.loads(out)["mode"], "standalone")
        self.assertIn("is not usable (`akos rules contract` exited 1", err)

    def test_other_contract_version_falls_back_to_standalone(self):
        home = self.stub(contract="""echo '{"rule_contract": 2, "rule_roots": true}'""")
        self.assertEqual(json.loads(self.cli("--akos-home", str(home))[1])["mode"], "standalone")

    def test_no_akos_anywhere_runs_standalone(self):
        code, out, err = self.cli()
        self.assertEqual(json.loads(out)["mode"], "standalone")
        self.assertIn("no compatible AKOS", err)

    def test_bad_explicit_akos_home_is_an_error_not_a_fallback(self):
        os.environ["AKOS_HOME"] = str(self.stub())
        self.assertEqual(self.cli("--akos-home", str(self.tmp / "nope"))[0], 1)

    def test_akos_timeout_is_a_clean_error(self):
        home = self.stub(run="sleep 5")
        with mock.patch.object(akos_bridge, "TIMEOUT_S", 1):
            code, out, err = self.cli("--akos-home", str(home))
        self.assertEqual((code, out), (1, ""))
        self.assertIn("timed out", err)

    def test_mode_akos_without_akos_is_a_usage_error(self):
        self.assertEqual(self.cli("--mode", "akos")[0], 1)

    def test_compatible_akos_that_returns_garbage_fails_closed(self):
        home = self.stub(run="echo 'Traceback: boom' >&2; exit 1")
        code, out, err = self.cli("--akos-home", str(home))
        self.assertEqual((code, out), (1, ""))
        self.assertIn("without JSON", err)

    def test_akos_exit_code_passes_through(self):
        home = self.stub(run=RUN_OK.replace('"ok"', '"error"') + "; exit 1")
        self.assertEqual(self.cli("--akos-home", str(home))[0], 1)

    def test_profile_comes_from_a_checked_project_config_only(self):
        (self.project / ".akos").mkdir()
        (self.project / ".akos" / "config.md").write_text("profile: Production\n")
        home = self.stub()
        self.cli("--akos-home", str(home))
        self.assertIn("--profile=Production", self.calls(home)[-1])
        rejected = self.stub(check=2)
        (rejected / "bin" / "calls.log").unlink()
        self.cli("--akos-home", str(rejected))
        self.assertNotIn("--profile", self.calls(rejected)[-1])

    def test_evidence_goes_only_to_an_akos_that_reads_it(self):
        ev = self.tmp / "evidence.json"
        ev.write_text("{}")
        home = self.stub(contract=CONTRACT_EVIDENCE)
        self.cli("--akos-home", str(home), "--evidence", str(ev))
        self.assertIn(f"--evidence {ev}", self.calls(home)[-1])

        older = self.stub()  # same folder, contract without evidence_contract
        (older / "bin" / "calls.log").unlink()
        code, _, err = self.cli("--akos-home", str(older), "--evidence", str(ev))
        self.assertEqual(code, 0)
        self.assertNotIn("--evidence", self.calls(older)[-1])
        self.assertIn("--evidence needs an AKOS that reads external evidence", err)
        _, _, err = self.cli("--mode", "standalone", "--evidence", str(ev))
        self.assertIn("ignored", err)

    @unittest.skipUnless(os.environ.get("AKOS_REAL_HOME"), "set AKOS_REAL_HOME to run against a real AKOS")
    def test_real_akos_attaches_lab_evidence_to_every_finding_it_names(self):
        self.project = KIT / "benchmarks" / "cases"
        os.environ["PATH"] = os.environ.get("AKOS_TEST_PATH", "/usr/bin:/bin")
        alone = json.loads(self.cli("--mode", "standalone")[1])
        record = lab_evidence.build(self.project, alone, None, None)  # no run: every finding untested
        ev = self.tmp / "evidence.json"
        ev.write_text(json.dumps(record))
        code, out, err = self.cli("--mode", "akos", "--akos-home", os.environ["AKOS_REAL_HOME"], "--evidence", str(ev))
        result = json.loads(out)
        self.assertNotIn("ignored", err)
        self.assertEqual(result["summary"]["observed"]["attached"], len(result["findings"]))
        self.assertEqual(result["summary"]["observed"]["unmatched"], 0)
        self.assertEqual({f["observed"]["status"] for f in result["findings"]}, {"untested"})
        self.assertEqual({f["observed"]["source"] for f in result["findings"]}, {lab_evidence.SOURCE})

    @unittest.skipUnless(os.environ.get("AKOS_REAL_HOME"), "set AKOS_REAL_HOME to run against a real AKOS")
    def test_real_akos_and_standalone_agree_on_the_corpus(self):
        def keys(result):
            return sorted((f["rule_id"], f["evidence"][0]["path"], f["evidence"][0]["line_start"],
                           f["severity"], f["confidence"]) for f in result["findings"])
        self.project = KIT / "benchmarks" / "cases"
        os.environ["PATH"] = os.environ.get("AKOS_TEST_PATH", "/usr/bin:/bin")
        akos = json.loads(self.cli("--mode", "akos", "--akos-home", os.environ["AKOS_REAL_HOME"])[1])
        alone = json.loads(self.cli("--mode", "standalone")[1])
        self.assertEqual(akos["mode"], "akos")
        self.assertEqual(keys(akos), keys(alone))


if __name__ == "__main__":
    unittest.main()
