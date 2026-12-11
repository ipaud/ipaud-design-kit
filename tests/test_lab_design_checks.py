import os
import sys
import tempfile
import threading
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from helpers import KIT

sys.path.insert(0, str(KIT / "lab"))
sys.path.insert(0, str(KIT / "scripts"))
import evidence  # noqa: E402
import standalone  # noqa: E402
import visual  # noqa: E402

PLAYWRIGHT = os.environ.get("IPAUD_TEST_PLAYWRIGHT_DIR")
DESIGN = {"transition-all", "gradient-text", "glass-contrast", "radius-scale", "shadow-scale"}

DEFECTS_CSS = """\
body { background: #fff; margin: 0; }
.fade { transition: all .2s; }
.grad { background: linear-gradient(90deg, #ffe0e0, #ffffff); -webkit-background-clip: text; background-clip: text; color: transparent; }
.glass { backdrop-filter: blur(8px); background: rgba(255, 255, 255, .2); color: #fff; padding: 8px; }
.r1 { border-radius: 3px; } .r2 { border-radius: 5px; } .r3 { border-radius: 7px; } .r4 { border-radius: 11px; }
.s1 { box-shadow: 0 1px 2px #0003; } .s2 { box-shadow: 0 2px 4px #0003; }
.s3 { box-shadow: 0 3px 9px #0004; } .s4 { box-shadow: 0 9px 30px #0005; }
"""
DEFECTS_HTML = """<!doctype html><link rel="stylesheet" href="styles.css">
<p class="fade">fade</p><h2 class="grad">Gradient heading</h2><div class="glass">Glass text</div>
<div class="r1 s1">a</div><div class="r2 s2">b</div><div class="r3 s3">c</div><div class="r4 s4">d</div>"""

CLEAN_CSS = """\
body { background: #fff; margin: 0; }
.btn { transition: opacity .2s; border-radius: 6px; box-shadow: 0 1px 2px #0003; }
.card { border-radius: 12px; }
.grad { background: linear-gradient(90deg, #111111, #333333); -webkit-background-clip: text; background-clip: text; color: #111; }
.glass { backdrop-filter: blur(8px); background: rgba(255, 255, 255, .9); color: #111; padding: 8px; }
@media (prefers-reduced-transparency: reduce) { .glass { backdrop-filter: none; background: #fff; } }
"""
CLEAN_HTML = """<!doctype html><link rel="stylesheet" href="styles.css">
<button class="btn">Buy</button><div class="card">card</div><h2 class="grad">Gradient heading</h2>
<div class="glass">Glass text</div>"""


@unittest.skipUnless(PLAYWRIGHT, "set IPAUD_TEST_PLAYWRIGHT_DIR to a folder with node_modules/playwright")
class RealDesignChecks(unittest.TestCase):
    def serve(self, css, html, extra=None, routes=("/",)):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        project = Path(tmp.name).resolve()
        (project / "styles.css").write_text(css)
        (project / "index.html").write_text(html)
        for name, text in (extra or {}).items():
            (project / name).write_text(text)
        SimpleHTTPRequestHandler.log_message = lambda *a: None
        srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(project)))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        run = visual.capture(project, {"base_url": f"http://127.0.0.1:{srv.server_address[1]}", "routes": list(routes),
                                       "viewports": [390, 1440], "themes": ["light", "dark"]}, PLAYWRIGHT, None)
        self.assertEqual(run["status"], "ok", run.get("error") or [x for x in run["shots"] + run["checks"] if x.get("status") == "error"])
        return project, run

    def results(self, run, theme="light"):
        return {c["check"]: c for c in run["checks"] if c["check"] in DESIGN and c["theme"] == theme}

    def test_planted_defects_fail_each_design_check(self):
        project, run = self.serve(DEFECTS_CSS, DEFECTS_HTML)
        got = self.results(run)
        self.assertEqual({k: c["status"] for k, c in got.items()}, dict.fromkeys(DESIGN, "fail"))
        self.assertEqual({c["check"] for c in run["checks"] if c["theme"] == "dark"} & DESIGN,
                         {"gradient-text", "glass-contrast"})  # contrast depends on the theme; scales do not
        self.assertIn("4 distinct rendered corner radii", got["radius-scale"]["detail"])
        self.assertEqual(got["transition-all"]["targets"][0]["classes"], ["fade"])
        r = evidence.attach(project, standalone.scan(project), write=False)
        status = {f["rule_id"]: f["status"] for f in r["findings"]}
        for rule in ("DK_TRANSITION_ALL", "DK_GRADIENT_TEXT", "DK_GLASS_NO_FALLBACK"):
            self.assertEqual(status.get(rule), "matched", (rule, status))
        self.assertIn(status.get("DK_RADIUS_SCALE_DRIFT"), {"matched", "reproduced"})

    def test_clean_page_passes_and_reduced_transparency_is_seen(self):
        _, run = self.serve(CLEAN_CSS, CLEAN_HTML)
        got = self.results(run)
        self.assertEqual({k: c["status"] for k, c in got.items()}, dict.fromkeys(DESIGN, "pass"), got)
        self.assertIn("reduced transparency changes 1 of 1", got["glass-contrast"]["detail"])

    def test_nothing_to_measure_is_not_a_pass(self):
        _, run = self.serve("body { margin: 0; }", "<!doctype html><p>plain</p>")
        got = self.results(run)
        self.assertEqual((got["gradient-text"]["status"], got["glass-contrast"]["status"]), ("n/a", "n/a"))

    def test_hostile_page_stays_bounded(self):
        nested = '<div class="glass">' * 300 + "deep" + "</div>" * 300
        html = (f'<!doctype html><link rel="stylesheet" href="styles.css"><p id="{"x" * 100000}" class="fade">long</p>'
                '<div class="glass"><span class="clip">clipped</span></div>' + nested)
        css = DEFECTS_CSS + ".clip { color: transparent; }\n"
        _, run = self.serve(css, html)
        got = self.results(run)
        glass = got["glass-contrast"]
        self.assertIn("first 50 panels", glass["detail"])
        self.assertIn("1 not measurable (transparent text fill)", glass["detail"])
        self.assertTrue(all(len(i) <= 400 for c in run["checks"] for i in c["items"]))
        self.assertLessEqual(len(got["transition-all"]["items"][0]), 120)

    def test_reduced_transparency_does_not_leak_after_an_error(self):
        # The first route breaks getComputedStyle while reduced transparency is emulated, so the
        # measurement fails half-way; a leaked emulation would then break every later check.
        trap = ("<script>const real = window.getComputedStyle; window.getComputedStyle = (...a) => {"
                " if (matchMedia('(prefers-reduced-transparency: reduce)').matches) throw new Error('trap');"
                " return real(...a); };</script>")
        _, run = self.serve(CLEAN_CSS, CLEAN_HTML + trap, {"clean.html": CLEAN_HTML}, routes=("/", "/clean.html"))
        later = [c for c in run["checks"] if c["check"] == "glass-contrast" and c["route"] == "/clean.html"
                 and c["theme"] == "light"]
        self.assertIn("reduced transparency changes 1 of 1", later[0]["detail"])


if __name__ == "__main__":
    unittest.main()
