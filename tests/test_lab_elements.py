"""Element harness: elements of pages (a route and a CSS selector) for projects
without Storybook. Validation, their own capture space, the API, and a real capture
where only the chosen element is shot and checked."""
import json
import os
import struct
import sys
import tempfile
import threading
import time
import unittest
import zlib
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from helpers import KIT

sys.path.insert(0, str(KIT / "lab"))
import elements  # noqa: E402
import visual  # noqa: E402

PLAYWRIGHT = os.environ.get("IPAUD_TEST_PLAYWRIGHT_DIR")
BASE = {"base_url": "http://localhost:3000", "viewports": [390], "themes": ["light"]}


class Parse(unittest.TestCase):
    def test_route_and_selector_pairs_are_checked_and_deduplicated(self):
        got = elements.parse({**BASE, "elements": [{"route": "/", "selector": " header nav "},
                                                    {"route": "/", "selector": "header nav"},
                                                    {"route": "/pricing", "selector": '.plan[data-tier="pro"]'}]})
        self.assertEqual(got, [{"route": "/", "selector": "header nav"},
                               {"route": "/pricing", "selector": '.plan[data-tier="pro"]'}])

    def test_refusals(self):
        bad = [[], [{"route": "/"}], [{"route": "/", "selector": "  "}], [{"route": "/", "selector": "a\nb"}],
               [{"route": "/", "selector": "x" * 201}], [{"route": "//evil", "selector": "a"}], ["/ a"],
               [{"route": "/", "selector": "a"}] * 31]
        for items in bad:
            with self.assertRaises(visual.CaptureError, msg=repr(items)[:80]):
                elements.parse({**BASE, "elements": items})
        with self.assertRaises(visual.CaptureError):
            elements.parse({**BASE, "base_url": "http://example.com", "elements": [{"route": "/", "selector": "a"}]})

    def test_saved_elements_are_rechecked(self):
        self.assertEqual(elements.saved({**BASE, "elements": [{"route": "/", "selector": "nav"}]}),
                         [{"route": "/", "selector": "nav"}])
        self.assertEqual(elements.saved({**BASE, "elements": [{"route": "/", "selector": "a\x1bb"}]}), [])
        self.assertEqual(elements.saved(None), [])


class Space(unittest.TestCase):
    def test_elements_have_their_own_runs_and_keep_their_job(self):
        from test_lab_visual import fake_node
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            project = tmp / "app"
            project.mkdir()
            (tmp / "node_modules" / "playwright").mkdir(parents=True)
            (tmp / "node_modules" / "playwright" / "package.json").write_text("{}")
            items = [{"route": "/", "selector": "nav"}, {"route": "/", "selector": ".card"}]
            run = elements.capture(project, {**BASE, "elements": items}, str(tmp), fake_node(tmp))
            self.assertEqual(run["status"], "ok")
            self.assertEqual(run["job"]["elements"], items)
            self.assertEqual(run["job"]["routes"], ["/"])
            self.assertEqual(len(visual.list_runs(project, "elements")), 1)
            self.assertEqual(visual.list_runs(project), [])  # the pages space is untouched
            self.assertEqual(visual.saved_job(project, "elements")["elements"], items)
            self.assertIsNone(visual.saved_job(project))  # nor the pages' last job


# A card with defects inside it, a clean box, and defects outside both: a grey paragraph,
# a 2000px strip, an endless spinner and a button with no focus style. Only what is inside
# the chosen element may be reported.
SITE = """<!doctype html><html><head><meta name="viewport" content="width=device-width"><style>
body{margin:0;font:16px sans-serif;background:#fff;color:#111}
.card{width:300px;padding:20px;margin:20px} .card .pale{color:#aaa} .card .tiny{font-size:10px}
.card .bare{transition:all .2s} .card .bare:focus{outline:none}
.card a.ok:focus-visible{outline:2px solid #000;outline-offset:2px}
.good{width:200px;padding:10px} .good button{font-size:16px;padding:8px 16px;background:#000;color:#fff;border:0}
.good button:focus-visible{outline:2px solid #000;outline-offset:2px}
.loud{color:#bbb} .wide{width:2000px;height:4px} .spin{width:9px;height:9px;animation:r 1s infinite}
@keyframes r{to{opacity:0}} .outside:focus{outline:none}
</style></head><body>
<button class="outside">Outside</button><p class="loud">Grey outside text</p><div class="wide"></div><div class="spin"></div>
<section class="card"><h2>Card</h2><p class="pale">Pale note</p><p class="tiny">Tiny print</p>
<button class="bare">Buy</button> <a class="ok" href="#x">More</a></section>
<div class="good"><button>Go</button></div><i class="dup">a</i><i class="dup">b</i><p class="gone" hidden>x</p>
<div class="tall" style="height:9000px"></div>
<script>setTimeout(() => document.body.insertAdjacentHTML("beforeend", '<p class="late">Late</p>'), 1500)</script>
</body></html>"""


def png_size(path: Path) -> tuple[int, int]:
    return struct.unpack(">II", path.read_bytes()[16:24])


def png(w: int, h: int, rgb: tuple[int, int, int]) -> bytes:
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))  # noqa: E731
    rows = b"".join(b"\0" + bytes(rgb) * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def pixel(path: Path, x: int, y: int) -> tuple[int, ...]:
    """One pixel of an 8-bit RGB or RGBA PNG (as Chromium writes them)."""
    b = path.read_bytes()
    w, h, _, kind = struct.unpack(">IIBB", b[16:26])
    data, i = b"", 8
    while i < len(b):
        n = struct.unpack(">I", b[i:i + 4])[0]
        data += b[i + 8:i + 8 + n] if b[i + 4:i + 8] == b"IDAT" else b""
        i += 12 + n
    raw, bpp = zlib.decompress(data), 4 if kind == 6 else 3
    stride, prev = w * bpp, bytearray(w * bpp)
    for row in range(y + 1):
        f, line = raw[row * (stride + 1)], bytearray(raw[row * (stride + 1) + 1:(row + 1) * (stride + 1)])
        for k in range(stride):
            a, up, c = line[k - bpp] if k >= bpp else 0, prev[k], prev[k - bpp] if k >= bpp else 0
            pa, pb, pc = abs(up - c), abs(a - c), abs(a + up - 2 * c)
            line[k] = (line[k] + (0, a, up, (a + up) // 2, a if pa <= pb and pa <= pc else up if pb <= pc else c)[f]) & 255
        prev = line
    return tuple(prev[x * bpp:x * bpp + 3])


@unittest.skipUnless(PLAYWRIGHT, "set IPAUD_TEST_PLAYWRIGHT_DIR to a folder with node_modules/playwright")
class RealElementCapture(unittest.TestCase):
    def test_only_the_chosen_element_is_shot_and_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            site, project = Path(tmp) / "site", Path(tmp) / "app"
            site.mkdir()
            project.mkdir()
            (site / "index.html").write_text(SITE)
            SimpleHTTPRequestHandler.log_message = lambda *a: None
            srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(site)))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                items = [{"route": "/", "selector": s} for s in (".card", ".good", ".good button", ".missing", ".dup", "div[", ".late", ".gone", ".tall")]
                run = elements.capture(project, {"base_url": f"http://127.0.0.1:{srv.server_address[1]}",
                                                 "elements": items, "viewports": [390], "themes": ["light"]}, PLAYWRIGHT, None)
                self.assertEqual(run["status"], "partial")
                shots = {s["selector"]: s for s in run["shots"]}
                self.assertEqual(shots[".missing"]["error"], "no element matches .missing on /")
                self.assertIn("not a valid selector", shots["div["]["error"])
                self.assertEqual(shots[".dup"]["note"], "2 elements match; the first is captured")
                out = visual.lab_dir(project) / "elements" / "runs" / run["id"] / "shots"
                self.assertEqual(png_size(out / shots[".card"]["name"])[0], 340)  # the card's box, not the page
                self.assertEqual(len({s["name"] for s in run["shots"]}), 9)
                self.assertEqual(shots[".late"]["status"], "ok")  # rendered 1.5 s after load
                self.assertEqual(shots[".gone"]["error"], "the first match of .gone has no size (hidden or empty)")
                self.assertEqual((shots[".tall"]["clipped_at"], png_size(out / shots[".tall"]["name"])[1]), (8000, 8000))

                def check(selector, name):
                    return next(c for c in run["checks"] if c.get("selector") == selector and c["check"] == name)

                card = lambda name: check(".card", name)  # noqa: E731
                self.assertEqual(card("text-contrast")["status"], "fail")
                self.assertEqual([i.split(" ")[0] for i in card("text-contrast")["items"]], ["p.pale"])
                self.assertEqual(card("tiny-text")["items"], ["p.tiny (10px)"])
                self.assertEqual(card("transition-all")["status"], "fail")
                self.assertIn("1 pointer target measured", card("target-size")["detail"])  # button.bare; a.ok is in a sentence
                self.assertEqual(card("focus-visible")["items"], ["button.bare"])
                self.assertIn("2 controls of the element focused in turn; 1 show no visible change", card("focus-visible")["detail"])
                self.assertEqual(card("focus-contrast")["status"], "pass")  # a.ok's black ring, after one Tab
                hover = next(c for c in run["checks"] if c.get("selector") == ".card" and c.get("state") == "hover")
                self.assertIn("2 controls hovered with text measured", hover["detail"])
                self.assertEqual((card("overflow")["status"], card("reduced-motion")["status"]), ("pass", "pass"))
                self.assertFalse([c for c in run["checks"] if c["check"] == "keyboard-trap"])  # page-only
                for name in ("text-contrast", "tiny-text", "overflow", "focus-visible", "reduced-motion", "transition-all"):
                    self.assertEqual(check(".good", name)["status"], "pass", name)
                self.assertIn("1 control of the element focused in turn; 0 show", check(".good button", "focus-visible")["detail"])
            finally:
                srv.shutdown()
                srv.server_close()

    def test_lazy_images_are_loaded_before_the_shot(self):
        # A lazy image far below the fold, served late: shot before it loads, it is a blank box.
        class Slow(SimpleHTTPRequestHandler):
            def do_GET(self):
                if self.path.endswith(".png"):
                    time.sleep(0.3)
                return super().do_GET()

            def log_message(self, *a):
                pass

        with tempfile.TemporaryDirectory() as tmp:
            site, project = Path(tmp) / "site", Path(tmp) / "app"
            site.mkdir()
            project.mkdir()
            (site / "red.png").write_bytes(png(40, 40, (255, 0, 0)))
            (site / "index.html").write_text('<!doctype html><body style="margin:0;background:#fff">'
                                             '<div style="height:6000px"></div><div class="pic" style="width:40px">'
                                             '<img src="red.png" loading="lazy" width="40" height="40" style="display:block"></div>')
            srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Slow, directory=str(site)))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                base = {"base_url": f"http://127.0.0.1:{srv.server_address[1]}", "viewports": [390], "themes": ["light"]}
                page = visual.capture(project, {**base, "routes": ["/"]}, PLAYWRIGHT, None)
                el = elements.capture(project, {**base, "elements": [{"route": "/", "selector": ".pic"}]}, PLAYWRIGHT, None)
                lab = visual.lab_dir(project)
                self.assertEqual(pixel(lab / "runs" / page["id"] / "shots" / page["shots"][0]["name"], 20, 6020), (255, 0, 0))
                self.assertEqual(pixel(lab / "elements" / "runs" / el["id"] / "shots" / el["shots"][0]["name"], 20, 20), (255, 0, 0))
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
