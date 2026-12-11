import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
from contextlib import redirect_stdout
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from helpers import KIT

sys.path.insert(0, str(KIT / "lab"))
sys.path.insert(0, str(KIT / "scripts"))
import evidence  # noqa: E402
import standalone  # noqa: E402
import visual  # noqa: E402

CSS = """\
.btn:focus {
  color: red;
  outline: none;
}
.tiny { font-size: 10px; }
.wide { width: 900px; }
"""


def finding(rule, line, path="src/app.css", snippet=""):
    return {"rule_id": rule, "severity": "MEDIUM", "level": "B", "confidence": "Moderate",
            "evidence": [{"path": path, "line_start": line, "line_end": line, "snippet": snippet}]}


def check(rule, name, status, targets=(), route="/"):
    return {"rule_id": rule, "check": name, "status": status, "route": route, "viewport": 390, "theme": "light",
            "targets": list(targets)}


def target(*classes, id=""):
    return {"tag": "div", "id": id, "classes": list(classes)}


class Build(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name).resolve()
        (self.project / "src").mkdir()
        (self.project / "src" / "app.css").write_text(CSS)
        self.run = {"id": "20991231T235959000Z-deadbeef", "status": "ok", "job": {"base_url": "http://localhost:3000"},
                    "checks": [check("DK_FOCUS_OUTLINE_REMOVED", "focus-visible", "fail", [target("btn", "flex")]),
                               check("DK_TINY_TEXT", "tiny-text", "fail", [target("p-4", "flex", "text-sm")]),
                               check("DK_FIXED_WIDTH_OVERFLOW", "overflow", "pass"),
                               check("DK_FIXED_WIDTH_OVERFLOW", "overflow", "error")]}

    def tearDown(self):
        self._tmp.cleanup()

    def statuses(self, record):
        return {(f["rule_id"], f["line"]): (f["status"], [m["token"] for m in f["matched_by"]]) for f in record["findings"]}

    def test_each_status(self):
        scan = {"mode": "standalone", "status": "ok", "findings": [
            finding("DK_FOCUS_OUTLINE_REMOVED", 3, snippet="outline: none;"),
            finding("DK_TINY_TEXT", 5), finding("DK_FIXED_WIDTH_OVERFLOW", 6), finding("DK_RAW_COLOR", 2)]}
        r = evidence.build(self.project, scan, self.run, None)
        self.assertEqual(self.statuses(r), {
            # the selector two lines above the snippet ties .btn to the finding
            ("DK_FOCUS_OUTLINE_REMOVED", 3): ("matched", ["btn"]),
            # only generic or scale-utility names failed: no tie
            ("DK_TINY_TEXT", 5): ("reproduced", []),
            ("DK_FIXED_WIDTH_OVERFLOW", 6): ("not_reproduced", []),
            ("DK_RAW_COLOR", 2): ("untested", []),
        })
        self.assertEqual(r["counts"], {"matched": 1, "reproduced": 1, "not_reproduced": 1, "untested": 1})
        self.assertEqual(r["rules"]["DK_MOTION_NO_REDUCED_MOTION"]["status"], "untested")
        self.assertEqual(r["findings"][0]["path"], "src/app.css")
        self.assertFalse(r["findings"][0]["stale"])

    def test_focus_contrast_shares_the_focus_rule(self):
        run = {**self.run, "checks": [check("DK_FOCUS_OUTLINE_REMOVED", "focus-visible", "pass"),
                                      check("DK_FOCUS_OUTLINE_REMOVED", "focus-contrast", "fail", [target("pale")])]}
        r = evidence.build(self.project, {"findings": [finding("DK_FOCUS_OUTLINE_REMOVED", 3)]}, run, None)
        self.assertEqual(r["rules"]["DK_FOCUS_OUTLINE_REMOVED"]["check"], "focus-contrast/focus-visible")
        self.assertEqual((r["findings"][0]["status"], r["findings"][0]["reason"]), ("reproduced", "focus-contrast failed 1 of 2 times"))

    def test_no_run_means_untested_and_old_run_means_stale(self):
        scan = {"findings": [finding("DK_FOCUS_OUTLINE_REMOVED", 3)]}
        self.assertEqual(evidence.build(self.project, scan, None, None)["findings"][0]["status"], "untested")
        old = {**self.run, "id": "20000101T000000000Z-deadbeef"}
        self.assertTrue(evidence.build(self.project, scan, old, None)["findings"][0]["stale"])

    def test_motion_comparison_counts_for_reduced_motion(self):
        (self.project / "src" / "spin.css").write_text(".spinner { animation: r 1s infinite; }\n")
        motion_rec = {"at": "2026-12-10T00:00:00Z", "job": {"viewport": 1440}, "routes": [
            {"route": "/", "error": None, "elements": [{"effect": "loops", "normal": {"target": target("spinner")}}]}]}
        scan = {"findings": [finding("DK_MOTION_NO_REDUCED_MOTION", 1, "src/spin.css")]}
        f = evidence.build(self.project, scan, None, motion_rec)["findings"][0]
        self.assertEqual((f["status"], f["matched_by"][0]["check"]), ("matched", "motion-render"))

    def test_bad_input_is_refused_and_odd_findings_skipped(self):
        for scan in [None, [], {"findings": "x"}, {"findings": [{}] * (evidence.MAX_FINDINGS + 1)}]:
            with self.subTest(scan=str(scan)[:30]), self.assertRaises(evidence.EvidenceError):
                evidence.build(self.project, scan, None, None)
        r = evidence.build(self.project, {"findings": [1, {"rule_id": 3}, {"rule_id": "X", "evidence": [{}]},
                                                      finding("DK_TINY_TEXT", 5)]}, None, None)
        self.assertEqual((r["scan"]["findings"], r["scan"]["skipped_malformed"]), (1, 3))

    def test_record_is_an_akos_external_evidence_file(self):
        bad_lines = [finding("DK_TINY_TEXT", v) for v in (0, True, None, "5")] + [finding("DK_TINY_TEXT", 5, path="")]
        r = evidence.build(self.project, {"findings": bad_lines + [finding("DK_TINY_TEXT", 5)]}, self.run, None)
        self.assertEqual((r["akos_evidence_contract"], r["source"]), (1, "ipaud-design-kit lab"))
        self.assertEqual(r["scan"]["skipped_malformed"], 5)  # AKOS would refuse the whole file over one of them
        entry = r["findings"][0]
        self.assertEqual((entry["path"], entry["line"]), ("src/app.css", 5))
        self.assertIsInstance(entry["stale"], bool)
        self.assertIsInstance(entry["reason"], str)
        home = os.environ.get("AKOS_HOME")
        if home:  # the same file through AKOS's own validator
            sys.path.insert(0, str(Path(home) / "rules"))
            import observed
            self.assertIn(("DK_TINY_TEXT", "src/app.css", 5), observed.load(self._write(r))["index"])

    def test_akos_keys_hold_past_the_budget_for_long_paths_and_in_huge_files(self):
        long_dir = self.project / ("d" * 120) / ("e" * 120)
        long_dir.mkdir(parents=True)
        (long_dir / "x.css").write_text(CSS)
        long_rel = long_dir.relative_to(self.project).as_posix() + "/x.css"
        scan = {"findings": [finding("DK_TINY_TEXT", 5, path=str(self.project / "src" / "app.css")),
                             finding("DK_TINY_TEXT", 5, path=long_rel)]}
        with mock.patch.object(evidence, "BUDGET_S", -1):  # every finding past the budget
            r = evidence.build(self.project, scan, self.run, None)
        self.assertEqual([e["path"] for e in r["findings"]], ["src/app.css", long_rel])
        self.assertEqual({e["status"] for e in r["findings"]}, {"untested"})
        with mock.patch.object(evidence, "AKOS_MAX_BYTES", 10):
            r = evidence.build(self.project, scan, self.run, None)
        self.assertTrue(r["matched_by_dropped"])
        self.assertEqual({len(e["matched_by"]) for e in r["findings"]}, {0})

    def _write(self, record):
        f = self.project / "evidence.json"
        f.write_text(json.dumps(record))
        return f

    def test_planted_runs_cost_linear_work_and_odd_shapes_do_not_crash(self):
        import time
        big = [check("DK_TINY_TEXT", "tiny-text", "fail", [target(*[f"c{i}-{j}" for j in range(30)]) for i in range(500)])
               for _ in range(2000)]
        odd = [{"rule_id": ["x"], "status": "fail"}, {"rule_id": "DK_TINY_TEXT", "status": "fail", "targets": 7},
               {"rule_id": "DK_TINY_TEXT", "status": "fail", "targets": [{"classes": "abc"}, None]}]
        run = {**self.run, "checks": odd + big}
        scan = {"findings": [{**finding("DK_TINY_TEXT", 5), "evidence": [
            {"path": "src/app.css", "line_start": 1, "line_end": 10 ** 9}] * 5}] * 2000 +
            [finding("DK_TINY_TEXT", 1, "a\x00b"), finding("DK_TINY_TEXT", 1, "\ud800")]}
        motion_rec = {"job": ["x"], "routes": [{"route": "/", "elements": [{"effect": "loops", "normal": 3}]}, 5]}
        start = time.monotonic()
        r = evidence.build(self.project, scan, run, motion_rec)
        self.assertLess(time.monotonic() - start, 15)
        self.assertEqual(r["counts"]["reproduced"], 2002)
        self.assertEqual(r["provenance"], evidence.PROVENANCE)

    def test_variant_prefixed_classes_match_their_parts(self):
        (self.project / "src" / "M.tsx").write_text('export const M = () => <div className="md:w-[900px] p-6" />\n')
        run = {**self.run, "checks": [check("DK_FIXED_WIDTH_OVERFLOW", "overflow", "fail", [target("md:w-[900px]", "p-6")])]}
        f = evidence.build(self.project, {"findings": [finding("DK_FIXED_WIDTH_OVERFLOW", 1, "src/M.tsx")]}, run, None)
        self.assertEqual([m["token"] for m in f["findings"][0]["matched_by"]], ["md:w-[900px]"])

    def test_files_outside_the_project_are_not_read(self):
        outside = Path(self._tmp.name).parent / f"secret-{os.getpid()}.css"
        outside.write_text(".btn { outline: none; }\n")
        self.addCleanup(outside.unlink)
        scan = {"findings": [finding("DK_FOCUS_OUTLINE_REMOVED", 1, str(outside))]}
        f = evidence.build(self.project, scan, self.run, None)["findings"][0]
        self.assertEqual(f["status"], "reproduced")  # .btn is only in the unread file

    def test_attach_writes_the_file_and_picks_the_newest_rendered_run(self):
        runs = visual.subdir(self.project, "runs")
        for rid, status in [("20261201T000000000Z-aaaaaaaa", "ok"), ("20261202T000000000Z-bbbbbbbb", "error")]:
            (runs / rid).mkdir()
            (runs / rid / "run.json").write_text(json.dumps({**self.run, "status": status}))
        r = evidence.attach(self.project, {"findings": [finding("DK_FOCUS_OUTLINE_REMOVED", 3)]})
        self.assertEqual(r["sources"]["visual_run"], "20261201T000000000Z-aaaaaaaa")
        self.assertEqual(evidence.load(self.project)["counts"]["matched"], 1)
        with self.assertRaises(evidence.EvidenceError):
            evidence.attach(self.project, {"findings": []}, "20990101T000000000Z-00000000")

    def story_run(self, *checks, rid="20991231T235959000Z-cafecafe"):
        return {"id": rid, "status": "ok", "job": {"base_url": "http://localhost:6006"}, "checks": list(checks),
                "stories": {"button--primary": {"title": "Button", "name": "Primary",
                                                "import_path": "./src/Button/Button.stories.tsx"},
                            "card--glass": {"title": "UI/Card", "name": "Glass", "import_path": ""}}}

    def test_a_failing_story_matches_its_components_files_only(self):
        route = lambda sid: f"/iframe.html?id={sid}&viewMode=story"
        (self.project / "src" / "Button").mkdir()
        (self.project / "src" / "Button" / "Button.module.css").write_text(".root { transition: all .2s; }\n")
        (self.project / "src" / "Card.css").write_text(".card { transition: all 1s; }\n")
        story_run = self.story_run(check("DK_TRANSITION_ALL", "transition-all", "fail", [target("root")], route("button--primary")),
                                   check("DK_TRANSITION_ALL", "transition-all", "pass", [], route("card--glass")),
                                   check("DK_TRANSITION_ALL", "transition-all", "fail", [], "/planted"))
        scan = {"findings": [finding("DK_TRANSITION_ALL", 1, "src/Button/Button.module.css"),
                             finding("DK_TRANSITION_ALL", 1, "src/Card.css")]}
        r = evidence.build(self.project, scan, None, None, story_run)
        button, card = r["findings"]
        self.assertEqual(button["status"], "matched")
        self.assertEqual([m.get("story") for m in button["matched_by"]], ["button--primary", None])  # story, then the .root class
        self.assertEqual(button["matched_by"][0]["via"], "component name 'button'")
        self.assertIn("in story button--primary of this component", button["reason"])
        # Card's story passed, but the rule failed elsewhere: reproduced, not tied.
        self.assertEqual((card["status"], card["matched_by"]), ("reproduced", []))
        self.assertEqual(r["rules"]["DK_TRANSITION_ALL"]["routes"], ["story button--primary", "story card--glass"])
        self.assertEqual((r["sources"]["story_run"], r["sources"]["storybook_url"]), (story_run["id"], "http://localhost:6006"))
        with_args = self.story_run(check("DK_TRANSITION_ALL", "transition-all", "pass", [], route("button--primary") + "&args=label:A+b"))
        self.assertEqual(evidence.build(self.project, scan, None, None, with_args)["rules"]["DK_TRANSITION_ALL"]["routes"],
                         ["story button--primary with label:A b"])
        passing = self.story_run(check("DK_TRANSITION_ALL", "transition-all", "pass", [], route("button--primary")))
        f = evidence.build(self.project, {"findings": scan["findings"][:1]}, None, None, passing)["findings"][0]
        self.assertEqual((f["status"], f["reason"]), ("not_reproduced", "transition-all passed on story button--primary"))

    def test_attach_picks_the_newest_story_run_and_the_older_run_sets_stale(self):
        runs = visual._ensure_space(self.project, "components") / "runs"
        runs.mkdir()
        old = "20000101T000000000Z-aaaaaaaa"
        (runs / old).mkdir()
        (runs / old / "run.json").write_text(json.dumps(self.story_run(rid=old)))
        r = evidence.attach(self.project, {"findings": [finding("DK_FOCUS_OUTLINE_REMOVED", 3)]}, write=False)
        self.assertEqual(r["sources"]["story_run"], old)
        self.assertTrue(r["findings"][0]["stale"])
        with self.assertRaisesRegex(evidence.EvidenceError, "no such story run"):
            evidence.attach(self.project, {"findings": []}, story_run_id="20990101T000000000Z-00000000")

    def test_planted_story_runs_stay_cheap_and_never_hide_page_evidence(self):
        route = "/iframe.html?id=button--primary&viewMode=story"
        planted = self.story_run(*[{**check("DK_TRANSITION_ALL", "transition-all", "fail", [], route), "viewport": {"x": 1}}] * 500)
        planted["stories"]["button--primary"] = {"import_path": "a/" * 2_000_000, "title": "b/" * 2_000_000}
        start = time.monotonic()
        r = evidence.build(self.project, {"findings": [finding("DK_TRANSITION_ALL", 1, "src/Button.css")]}, None, None, planted)
        self.assertLess(time.monotonic() - start, 5)
        self.assertEqual((r["findings"][0]["status"], r["findings"][0]["matched_by"]), ("reproduced", []))
        # A linked story space is refused, but only when a story run is asked for by name.
        visual._ensure_lab_dir(self.project)
        elsewhere = self.project / "elsewhere"
        elsewhere.mkdir()
        (visual.lab_dir(self.project) / "components").symlink_to(elsewhere)
        r = evidence.attach(self.project, {"findings": [finding("DK_TINY_TEXT", 5)]}, write=False)
        self.assertIsNone(r["sources"]["story_run"])
        with self.assertRaises(visual.CaptureError):
            evidence.attach(self.project, {"findings": []}, write=False, story_run_id="20990101T000000000Z-00000000")

    def test_cli_prints_without_writing(self):
        scan_file = self.project / "scan.json"
        scan_file.write_text(json.dumps({"findings": [finding("DK_TINY_TEXT", 5)]}))
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(evidence.main([str(self.project), "--scan", str(scan_file), "--no-write"]), 0)
        self.assertEqual(json.loads(out.getvalue())["schema"], evidence.SCHEMA)
        self.assertFalse((self.project / ".ipaud").exists())


PLAYWRIGHT = os.environ.get("IPAUD_TEST_PLAYWRIGHT_DIR")
SITE_CSS = """.btn:focus { outline: none; }
.spinner { width: 9px; height: 9px; animation: r 1s infinite; }
@keyframes r { to { opacity: 0; } }
.caption { font-size: 10px; }
"""


@unittest.skipUnless(PLAYWRIGHT, "set IPAUD_TEST_PLAYWRIGHT_DIR to a folder with node_modules/playwright")
class RealBrowser(unittest.TestCase):
    def test_scan_capture_and_evidence_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp).resolve()
            (project / "styles.css").write_text(SITE_CSS)
            (project / "index.html").write_text('<!doctype html><link rel="stylesheet" href="styles.css">'
                                                '<button class="btn">Buy</button><div class="spinner"></div>'
                                                '<p class="caption">small print</p>')
            SimpleHTTPRequestHandler.log_message = lambda *a: None
            srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(project)))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                scan = standalone.scan(project)
                run = visual.capture(project, {"base_url": f"http://127.0.0.1:{srv.server_address[1]}", "routes": ["/"],
                                               "viewports": [390, 1440], "themes": ["light"]}, PLAYWRIGHT, None)
                self.assertEqual(run["status"], "ok", run.get("error"))
                r = evidence.attach(project, scan)
            finally:
                srv.shutdown()
                srv.server_close()
        got = {f["rule_id"]: (f["status"], [m["token"] for m in f["matched_by"]]) for f in r["findings"]}
        self.assertEqual(got["DK_FOCUS_OUTLINE_REMOVED"], ("matched", ["btn"]))
        self.assertEqual(got["DK_TINY_TEXT"], ("matched", ["caption"]))
        self.assertEqual(got["DK_MOTION_NO_REDUCED_MOTION"], ("matched", ["spinner"]))


if __name__ == "__main__":
    unittest.main()
