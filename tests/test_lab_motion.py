import json
import os
import stat
import sys
import tempfile
import textwrap
import threading
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from helpers import KIT

sys.path.insert(0, str(KIT / "lab"))
import compare  # noqa: E402
import motion  # noqa: E402
import tokens as tk  # noqa: E402
import visual  # noqa: E402
import _dk_text  # noqa: E402

CSS = """\
/* .x { animation: fake 9s infinite; } */
.spin { animation: spin 1s linear infinite; }
.card { transition: opacity .2s ease-out, transform 300ms cubic-bezier(0.2, 0, 0, 1); }
.fade { transition-duration: 250ms; transition-timing-function: steps(4, jump-end); }
.off { transition: none; }
@keyframes spin { to { transform: rotate(360deg); animation-timing-function: ease-in; } }
@media (prefers-reduced-motion: reduce) { * { animation-duration: 0.01ms !important; } }
"""
TSX = """\
export const A = () => <div className="transition-colors duration-200 ease-out">
  <p>Smooth transition here</p>
  <span className="animate-spin motion-reduce:animate-none" />
</div>;
"""
EDITS = [{"name": "--accent", "value": "oklch(60% 0.2 30)", "mode": "light", "role": "color"},
         {"name": "--accent", "value": "oklch(80% 0.1 30)", "mode": "dark", "role": "color"}]
TARGET = {"base_url": "http://127.0.0.1:5173", "routes": ["/"]}
PNG = b"\x89PNG\r\n\x1a\nfake"


def fake_node(tmp: Path) -> str:
    """Stands in for `node capture.mjs` in the motion and compare modes."""
    script = tmp / "fake-node-motion"
    script.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import json, sys, pathlib
        job = json.load(sys.stdin)
        if job["mode"] == "motion":
            spin = {{"key": "1:DIV", "selector": "div.spin", "running": 1, "loops": True,
                     "animation": {{"name": "spin", "duration_ms": 1000, "iterations": "infinite", "easing": "linear"}}}}
            print(json.dumps({{"routes": [{{"route": r, "normal": [spin], "reduce": [], "error": None}} for r in job["routes"]],
                              "blocked_requests": 0}}))
        else:
            out = pathlib.Path(job["out_dir"])
            pages = []
            for r in job["routes"]:
                name = (r.strip("/") or "root") + f"__{{job['viewport']}}__{{job['theme']}}.png"
                for kind in ("a", "b", "diff"):
                    (out / kind).mkdir(exist_ok=True)
                    (out / kind / name).write_bytes({PNG!r})
                pages.append({{"name": name, "route": r, "status": "ok", "ratio": 0.1, "same_size": True}})
            print(json.dumps({{"pages": pages, "blocked_requests": 0, "css": job["css"]}}))
        """))
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


class Inventory(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name)
        (self.project / "src").mkdir()
        (self.project / "src" / "app.css").write_text(CSS)
        (self.project / "src" / "App.tsx").write_text(TSX)

    def tearDown(self):
        self._tmp.cleanup()

    def test_lists_declarations_classes_and_keyframes_with_timing(self):
        inv = motion.inventory(self.project)
        rows = {(i["kind"], i["line"], i["property"]): i for i in inv["items"]}
        spin = rows[("animation", 2, "animation")]
        self.assertEqual((spin["selector"], spin["durations_ms"], spin["easings"], spin["infinite"]),
                         (".spin", [1000.0], ["linear"], True))
        card = rows[("transition", 3, "transition")]
        self.assertEqual((card["durations_ms"], card["easings"]), ([200.0, 300.0], ["ease-out", "cubic-bezier(0.2, 0, 0, 1)"]))
        self.assertEqual(rows[("transition", 4, "transition-timing-function")]["easings"], ["steps(4, jump-end)"])
        self.assertEqual(rows[("animation", 7, "animation-duration")]["reduced_motion"], "block")
        self.assertIn(("keyframes", 6, "@keyframes"), rows)
        # comments, `none`, and declarations inside @keyframes are not motion items
        self.assertNotIn(1, {i["line"] for i in inv["items"] if i["path"].endswith(".css")})
        self.assertFalse(any(i["selector"] == ".off" for i in inv["items"]))
        self.assertFalse(any("ease-in" == e for i in inv["items"] for e in i["easings"]))

    def test_tailwind_classes_get_tailwind_defaults_and_prose_is_skipped(self):
        classes = [i for i in motion.inventory(self.project)["items"] if i["kind"] == "class"]
        self.assertEqual([i["line"] for i in classes], [1, 3])  # line 2 is prose
        self.assertEqual((classes[0]["durations_ms"], classes[0]["easings"]), ([200.0], ["cubic-bezier(0, 0, 0.2, 1)"]))
        self.assertEqual((classes[1]["infinite"], classes[1]["reduced_motion"], classes[1]["durations_ms"]),
                         (True, "variant", [1000.0]))

    def test_summary_counts_distinct_timing_outside_reduced_motion_rules(self):
        s = motion.inventory(self.project)["summary"]
        self.assertEqual([d["ms"] for d in s["durations"]], [200.0, 250.0, 300.0, 1000.0])
        self.assertTrue(s["reduced_motion_guard"])
        self.assertEqual((s["loops"], s["keyframes"], s["reduced_motion_rules"]), (2, 1, 1))
        self.assertTrue(all(e["curve"] for e in s["easings"]))

    def test_curves(self):
        self.assertEqual(motion.curve("ease"), {"type": "bezier", "points": [0.25, 0.1, 0.25, 1]})
        self.assertEqual(motion.curve("cubic-bezier(.34, 1.56, .64, 1)")["points"], [0.34, 1.56, 0.64, 1])
        self.assertEqual(motion.curve("step-start"), {"type": "steps", "count": 1, "position": "start"})
        self.assertEqual(motion.curve("steps(3)"), {"type": "steps", "count": 3, "position": "end"})
        for bad in ["cubic-bezier(2, 0, 0, 1)", "cubic-bezier(a,b,c,d)", "steps(0)", "steps(1, jump-none)",
                    "linear(0, 0.5 50%, 1)", "bogus"]:
            with self.subTest(bad=bad):
                self.assertIsNone(motion.curve(bad))


class HostileFiles(unittest.TestCase):
    """A cloned project must not be able to hang a GET with crafted stylesheets."""

    def test_pathological_files_stay_fast(self):
        import time
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "open.css").write_text("animation:(\n" * 20000 + "--x:(\n" * 20000)
            (project / "media.css").write_text("@media (x){}\n" * 20000 + ".a{transition:opacity 1s}\n" * 20000)
            (project / "no-braces.css").write_text("transition: opacity 1s;\n" * 20000)
            (project / "App.tsx").write_text('<i className="animate-[' + "cubic-bezier(" * 40000 + ']" />\n')
            start = time.monotonic()
            motion.inventory(project)
            tk.extract(project)
            self.assertLess(time.monotonic() - start, 10)

    def test_text_index_matches_the_plain_helpers(self):
        text = tk._mask(Path(self._css()))
        index = tk.TextIndex(text)
        reduced = __import__("re").compile("prefers-reduced-motion")
        for offset in range(0, len(text), 7):
            self.assertEqual(index.line(offset), _dk_text.line_at(text, offset))
            self.assertEqual(index.selector(offset), _dk_text.block_at(text, offset)[0], offset)
            self.assertEqual(index.inside(offset, reduced),
                             any("prefers-reduced-motion" in h for h in _dk_text.enclosing_at_rules(text, offset)))

    def _css(self):
        f = tempfile.NamedTemporaryFile("w", suffix=".css", delete=False)
        f.write(CSS + "@media (prefers-reduced-motion: reduce) { @supports (x: y) { .z { transition: none; } } }\n")
        f.close()
        self.addCleanup(os.unlink, f.name)
        return f.name


class Join(unittest.TestCase):
    def el(self, key, ms=0.0, loops=False, running=0, transition=False):
        kind = "transition" if transition else "animation"
        return {"key": key, "selector": key, kind: {"duration_ms": ms}, "loops": loops, "running": running}

    def test_effect_of_reduced_motion_per_element(self):
        normal = [self.el("stops", 300, transition=True), self.el("gone", 300), self.el("same", 150, transition=True),
                  self.el("shorter", 1000), self.el("loop", 1000, loops=True, running=1)]
        reduce = [self.el("stops", 0.01, transition=True), self.el("same", 150, transition=True),
                  self.el("shorter", 200), self.el("loop", 1000, loops=True, running=1)]
        effects = {e["selector"]: e["effect"] for e in motion.join(normal, reduce)}
        self.assertEqual(effects, {"stops": "stops", "gone": "stops", "same": "unchanged", "shorter": "reduced",
                                   "loop": "loops"})
        self.assertEqual(motion.join(normal, reduce)[0]["effect"], "loops")  # worst first

    def test_odd_records_are_skipped(self):
        self.assertEqual(motion.join([None, "x", {"key": "a"}], [7]), [
            {"selector": None, "normal": {"key": "a"}, "reduce": None, "effect": "stops"}])


class Comparator(unittest.TestCase):
    def test_css_carries_only_the_chosen_theme_and_wins_over_the_project(self):
        job = compare.validate_job({**TARGET, "viewport": 390, "theme": "dark", "tokens": EDITS})
        self.assertEqual(job["tokens"], [{"name": "--accent", "value": "oklch(80% 0.1 30)"}])
        self.assertEqual(job["css"], ':root, .dark, [data-theme="dark"] {\n  --accent: oklch(80% 0.1 30) !important;\n}\n')

    def test_a_value_already_marked_important_stays_valid(self):
        job = compare.validate_job({**TARGET, "viewport": 390, "theme": "light",
                                    "tokens": [{**EDITS[0], "value": "red !important"}]})
        self.assertIn("--accent: red !important;", job["css"])

    def test_refuses_values_that_escape_and_bad_jobs(self):
        bad_tokens = [[{**EDITS[0], "value": "red; } body { display: none"}], [{**EDITS[0], "value": "x</style>"}],
                      [{**EDITS[0], "name": "color"}], "nope"]
        for tokens in bad_tokens:
            with self.subTest(tokens=tokens), self.assertRaises(ValueError):
                compare.validate_job({**TARGET, "viewport": 390, "theme": "light", "tokens": tokens})
        for patch in [{"viewport": 100}, {"viewport": "390"}, {"theme": "sepia"}, {"base_url": "https://example.com"},
                      {"routes": [f"/{i}" for i in range(11)]}, {"tokens": [EDITS[1]]}]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                compare.validate_job({**TARGET, "viewport": 390, "theme": "light", "tokens": EDITS, **patch})


class Runs(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.project = self.tmp / "app"
        self.project.mkdir()
        (self.tmp / "node_modules" / "playwright").mkdir(parents=True)
        (self.tmp / "node_modules" / "playwright" / "package.json").write_text("{}")
        self.node = fake_node(self.tmp)

    def tearDown(self):
        self._tmp.cleanup()

    def test_motion_render_joins_and_keeps_the_last_result(self):
        r = motion.render(self.project, {**TARGET, "routes": ["/", "/about"]}, None, self.node)
        self.assertEqual(r["status"], "ok")
        self.assertEqual([p["elements"][0]["effect"] for p in r["routes"]], ["stops", "stops"])
        self.assertEqual(motion.last_render(self.project)["routes"][1]["route"], "/about")

    def test_comparisons_are_kept_pruned_and_served_by_name_only(self):
        ids = [compare.run(self.project, {**TARGET, "viewport": 390, "theme": "light", "tokens": EDITS}, None, self.node)["id"]
               for _ in range(compare.KEEP + 1)]
        latest = compare.latest(self.project)
        self.assertEqual(latest["id"], ids[-1])
        self.assertEqual(len(visual.run_dirs(visual.lab_dir(self.project) / "compare")), compare.KEEP)
        self.assertIsNotNone(compare.image_path(self.project, ids[-1], "b", "root__390__light.png"))
        for args in [(ids[-1], "c", "root__390__light.png"), (ids[-1], "a", "../compare.json"), (ids[0], "a", "root__390__light.png")]:
            with self.subTest(args=args):
                self.assertIsNone(compare.image_path(self.project, *args))

    def test_a_link_in_place_of_a_lab_file_is_refused(self):
        elsewhere = self.tmp / "elsewhere.json"
        elsewhere.write_text("keep")
        lab = visual._ensure_lab_dir(self.project)
        os.symlink(elsewhere, lab / "motion.json")
        with self.assertRaises(visual.CaptureError):
            motion.render(self.project, TARGET, None, self.node)
        self.assertEqual(elsewhere.read_text(), "keep")
        os.symlink(self.tmp, lab / "compare")
        with self.assertRaises(visual.CaptureError):
            compare.run(self.project, {**TARGET, "viewport": 390, "theme": "light", "tokens": EDITS}, None, self.node)

    def test_planted_files_cannot_redirect_reads_or_block_writes(self):
        c = compare.run(self.project, {**TARGET, "viewport": 390, "theme": "light", "tokens": EDITS}, None, self.node)
        run_dir = visual.lab_dir(self.project) / "compare" / c["id"]
        record = json.loads((run_dir / "compare.json").read_text())
        (run_dir / "compare.json").write_text(json.dumps({**record, "id": "../../elsewhere"}))
        self.assertEqual(compare.latest(self.project)["id"], c["id"])
        other = self.tmp / "other"
        other.mkdir()
        (other / "root__390__light.png").write_bytes(PNG)
        os.rename(run_dir / "a", self.tmp / "a-old")
        os.symlink(other, run_dir / "a")
        self.assertIsNone(compare.image_path(self.project, c["id"], "a", "root__390__light.png"))
        os.mkfifo(visual.lab_dir(self.project) / "motion.json")  # would block a plain open for writing
        motion.render(self.project, TARGET, None, self.node)
        self.assertTrue((visual.lab_dir(self.project) / "motion.json").is_file())

    def test_without_playwright_nothing_runs_or_is_written(self):
        for call in (lambda: motion.render(self.project, TARGET, str(self.project), self.node),
                     lambda: compare.run(self.project, {**TARGET, "viewport": 390, "theme": "light", "tokens": EDITS},
                                         str(self.project), self.node)):
            with self.assertRaises(visual.CaptureError):
                call()
        self.assertFalse((self.project / ".ipaud").exists())


PLAYWRIGHT = os.environ.get("IPAUD_TEST_PLAYWRIGHT_DIR")
SITE = """<!doctype html><html><head><style>
:root { --accent: rgb(0, 0, 255); }
.spin { width: 20px; height: 20px; background: var(--accent); animation: r 1s linear infinite; }
.fade { transition: opacity 300ms ease-out; }
.slide { transition: transform 400ms ease; }
@keyframes r { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .fade { transition-duration: 0.01ms; } .slide { transition-duration: 100ms; } }
</style></head><body><h1 style="color: var(--accent)">Accent</h1>
<div class="spin"></div><p class="fade">fade</p><p class="slide">slide</p></body></html>"""


@unittest.skipUnless(PLAYWRIGHT, "set IPAUD_TEST_PLAYWRIGHT_DIR to a folder with node_modules/playwright")
class RealBrowser(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        site = Path(self._tmp.name) / "site"
        site.mkdir()
        (site / "index.html").write_text(SITE)
        self.project = Path(self._tmp.name) / "app"
        self.project.mkdir()
        SimpleHTTPRequestHandler.log_message = lambda *a: None
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(site)))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.target = {"base_url": f"http://127.0.0.1:{self.srv.server_address[1]}", "routes": ["/"]}

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self._tmp.cleanup()

    def test_reduced_motion_effect_is_read_from_the_rendered_page(self):
        r = motion.render(self.project, self.target, PLAYWRIGHT, None)
        self.assertEqual(r["status"], "ok", r.get("error"))
        effects = {e["selector"]: e["effect"] for e in r["routes"][0]["elements"]}
        self.assertEqual(effects, {"div.spin": "loops", "p.fade": "stops", "p.slide": "reduced"})

    def test_token_edit_changes_pixels_only_in_the_browser(self):
        edit = [{"name": "--accent", "value": "rgb(255, 0, 0)", "mode": "light", "role": "color"}]
        c = compare.run(self.project, {**self.target, "viewport": 390, "theme": "light", "tokens": edit}, PLAYWRIGHT, None)
        self.assertEqual(c["status"], "ok", c.get("error"))
        page = c["pages"][0]
        self.assertGreater(page["ratio"], 0)
        self.assertIsNotNone(compare.image_path(self.project, c["id"], "diff", page["name"]))
        # A page whose CSP forbids inline styles still gets the edit, and keeps its CSP.
        strict = Path(self._tmp.name) / "site" / "strict"
        strict.mkdir()
        (strict / "s.css").write_text(":root { --accent: rgb(0, 0, 255); } h1 { color: var(--accent); }")
        (strict / "index.html").write_text('<!doctype html><meta http-equiv="Content-Security-Policy" content="style-src \'self\'">'
                                           '<link rel="stylesheet" href="s.css"><h1>Accent heading</h1>')
        csp = compare.run(self.project, {**self.target, "routes": ["/strict/"], "viewport": 390, "theme": "light",
                                         "tokens": edit}, PLAYWRIGHT, None)
        self.assertGreater(csp["pages"][0]["ratio"], 0, csp)
        noop = [{**edit[0], "value": "rgb(0, 0, 255)"}]
        same = compare.run(self.project, {**self.target, "viewport": 390, "theme": "light", "tokens": noop}, PLAYWRIGHT, None)
        self.assertEqual(same["pages"][0]["ratio"], 0)


if __name__ == "__main__":
    unittest.main()
