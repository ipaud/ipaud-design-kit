"""Standalone runner: registry parsing, fail-closed errors, suppression, skips."""
import io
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
import scan as scan_cli  # noqa: E402
import standalone  # noqa: E402


def cli(argv) -> int:
    with redirect_stdout(io.StringIO()):
        return scan_cli.main(argv)


class RegistryParserCase(unittest.TestCase):
    def test_parses_every_kit_registry(self):
        rules = standalone.load_rules()
        self.assertEqual(len(rules), 12)
        for rule in rules:
            self.assertTrue(rule["id"].startswith("DK_"))
            self.assertIn(rule["severity"]["default"], standalone.SEVERITIES)
            self.assertIsInstance(rule["applies_to"]["glob"], list)
            self.assertTrue(all(isinstance(x, str) for x in rule["references"]))

    def test_rejects_shapes_it_does_not_understand(self):
        with self.assertRaises(standalone.RegistryError):
            standalone.parse_registry("severity:\n  profiles:\n    Prototype: LOW\n")
        with self.assertRaises(standalone.RegistryError):
            standalone.parse_registry("glob: ['single-quoted']\n")
        with self.assertRaises(standalone.RegistryError):
            standalone.parse_registry("status: stable  # wip\n")

    def test_registry_enum_typos_fail_closed(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        shutil.copytree(KIT / "rules", root / "rules", ignore=shutil.ignore_patterns("__pycache__"))
        reg = root / "rules/design/dk-tiny-text.yaml"
        reg.write_text(reg.read_text().replace("default: LOW", "default: Low"))
        result = standalone.scan(root, root)
        self.assertEqual((result["status"], result["errors"][0]["phase"]), ("error", "discovery"))

    @unittest.skipUnless(os.environ.get("AKOS_HOME"), "set AKOS_HOME to compare with AKOS's parser")
    def test_matches_akos_yaml_subset(self):
        sys.path.insert(0, str(Path(os.environ["AKOS_HOME"]) / "schemas"))
        import yaml_subset
        for path in sorted((KIT / "rules").glob("*/*.yaml")):
            with self.subTest(path=path.name):
                self.assertEqual(standalone.parse_registry(path.read_text()), yaml_subset.load(path))


class RunnerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.project = self.tmp / "project"
        self.project.mkdir()

    def write(self, rel, text):
        (self.project / rel).parent.mkdir(parents=True, exist_ok=True)
        (self.project / rel).write_text(text, encoding="utf-8")

    def kit_copy(self) -> Path:
        root = self.tmp / "kit"
        shutil.copytree(KIT / "rules", root / "rules", ignore=shutil.ignore_patterns("__pycache__"))
        return root

    def test_raising_detector_is_an_error_not_a_clean_result(self):
        self.write("a.css", ".a { transition: all 1s; }\n")
        root = self.kit_copy()
        (root / "rules/design/dk-transition-all.py").write_text("def run(files):\n    raise RuntimeError('boom')\n")
        result = standalone.scan(self.project, root)
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["errors"][0]["rule_id"], "DK_TRANSITION_ALL")
        self.assertIn("boom", result["errors"][0]["message"])

    def test_malformed_detector_output_is_an_error(self):
        self.write("a.css", ".a { transition: all 1s; }\n")
        root = self.kit_copy()
        (root / "rules/design/dk-transition-all.py").write_text("def run(files):\n    return [{'line': 1}]\n")
        self.assertEqual(standalone.scan(self.project, root)["status"], "error")

    def test_oversize_file_fails_closed(self):
        self.write("big.css", "a{}" * (standalone.MAX_FILE_BYTES // 3 + 1))
        result = standalone.scan(self.project)
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["errors"][0]["phase"], "read")

    def test_no_rules_is_an_error(self):
        (self.tmp / "empty" / "rules").mkdir(parents=True)
        self.assertEqual(standalone.scan(self.project, self.tmp / "empty")["status"], "error")

    def test_ignored_dirs_and_symlinks_are_skipped(self):
        self.write("node_modules/x/a.css", ".a { transition: all 1s; }\n")
        self.write("real.css", ".a { transition: opacity 1s; }\n")
        (self.project / "link.css").symlink_to(self.project / "node_modules/x/a.css")
        self.assertEqual(standalone.scan(self.project)["findings"], [])

    def test_fifo_is_skipped_not_read(self):
        os.mkfifo(self.project / "pipe.css")
        self.write("a.css", ".a { transition: all 1s; }\n")
        result = standalone.scan(self.project)
        self.assertEqual((result["status"], result["summary"]["findings"]), ("ok", 1))

    def test_total_bytes_budget_fails_closed(self):
        self.write("a.css", "a{}\n" * 100)
        self.write("b.css", "a{}\n" * 100)
        with mock.patch.object(standalone, "MAX_TOTAL_BYTES", 500):
            self.assertEqual(standalone.scan(self.project)["status"], "error")

    def test_suppression_needs_a_comment_and_the_right_id(self):
        self.write("a.css", "/* akos:allow DK_TRANSITION_ALL */\n.a { transition: all 1s; }\n")
        self.write("b.css", "/* akos:allow DK_TINY_TEXT */\n.b { transition: all 1s; }\n")
        self.write("C.tsx", 'const s = "akos:allow DK_TRANSITION_ALL"; const c = "transition-all"\n')
        files = sorted(Path(f["evidence"][0]["path"]).name for f in standalone.scan(self.project)["findings"])
        self.assertEqual(files, ["C.tsx", "b.css"])

    def test_scan_writes_nothing(self):
        self.write("a.css", ".a { transition: all 1s; animation: x 1s infinite; }\n")
        before = sorted(p.relative_to(self.project) for p in self.project.rglob("*"))
        self.assertEqual(cli([str(self.project), "--mode", "standalone", "--format", "json"]), 0)
        self.assertEqual(sorted(p.relative_to(self.project) for p in self.project.rglob("*")), before)

    def test_usage_errors_exit_1_not_2(self):
        # Exit 2 means a blocking finding: a CI gate must never read a typo as one (AKOS exits 1 too).
        for argv in ([str(self.project / "missing")], [str(self.project), "--fail-on", "medium"]):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
                cli(argv)
            self.assertEqual(caught.exception.code, 1, argv)

    def test_fail_on_turns_a_low_finding_into_exit_2(self):
        self.write("a.css", ".a { transition: all 1s; }\n")
        argv = [str(self.project), "--mode", "standalone", "--format", "json"]
        self.assertEqual(cli(argv), 0)
        self.assertEqual(cli(argv + ["--fail-on", "LOW"]), 2)
        self.assertEqual(cli(argv + ["--fail-on", "MEDIUM"]), 0)


if __name__ == "__main__":
    unittest.main()
