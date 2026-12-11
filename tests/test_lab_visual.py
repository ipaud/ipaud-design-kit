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
import visual  # noqa: E402

JOB = {"base_url": "http://localhost:3000", "routes": ["/", "/about"], "viewports": [1440, 390], "themes": ["dark", "light"]}
PNG = b"\x89PNG\r\n\x1a\nfake"


def fake_node(tmp: Path) -> str:
    """Stands in for `node capture.mjs`: reads the job, writes one screenshot
    per route x viewport x theme, prints a result like the real script."""
    script = tmp / "fake-node"
    script.write_text(textwrap.dedent(f"""\
        #!{sys.executable}
        import json, sys, pathlib
        job = json.load(sys.stdin)
        out = pathlib.Path(job["out_dir"]) / "shots"
        out.mkdir(parents=True)
        shots = []
        for t in job["themes"]:
            for w in job["viewports"]:
                for r in job["routes"]:
                    name = (r.strip("/").replace("/", "-") or "root") + f"__{{w}}__{{t}}.png"
                    (out / name).write_bytes({PNG!r})
                    shots.append({{"name": name, "route": r, "viewport": w, "theme": t, "status": "ok"}})
        diffs = [{{"name": s["name"], "status": "same", "ratio": 0}} for s in shots] if job["baseline_dir"] else []
        print(json.dumps({{"shots": shots, "checks": [{{"check": "overflow", "status": "fail"}}], "diffs": diffs,
                          "blocked_requests": 0}}))
        """))
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


class Validation(unittest.TestCase):
    def test_job_is_normalized(self):
        job = visual.validate_job({**JOB, "routes": ["/", "/", "/about"]})
        self.assertEqual(job, {**JOB, "routes": ["/", "/about"], "viewports": [390, 1440], "themes": ["light", "dark"]})

    def test_only_the_users_local_server(self):
        for url in ["https://example.com", "http://10.0.0.2:3000", "file:///etc/passwd", "http://user:pw@localhost:3000",
                    "javascript:alert(1)", None]:
            with self.subTest(url=url), self.assertRaises(visual.CaptureError):
                visual.validate_job({**JOB, "base_url": url})
        self.assertEqual(visual.validate_job({**JOB, "base_url": "http://[::1]:5173"})["base_url"], "http://[::1]:5173")

    def test_bad_routes_viewports_themes(self):
        bad = [{"routes": ["//evil.example/x"]}, {"routes": ["/\t/evil.example/x"]}, {"routes": ["/\x7f"]},
               {"themes": [["light"]]}, {"routes": ["about"]}, {"routes": []}, {"routes": ["/" + "a" * 400]},
               {"routes": ["/\\x"]}, {"viewports": [100]}, {"viewports": [True]}, {"viewports": list(range(400, 1200, 100))},
               {"themes": ["sepia"]}, {"themes": []}]
        for patch in bad:
            with self.subTest(patch=patch), self.assertRaises(visual.CaptureError):
                visual.validate_job({**JOB, **patch})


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

    def test_playwright_is_found_like_node_resolves_it_or_reported_missing(self):
        self.assertEqual(visual.find_playwright(self.project), self.tmp.resolve())  # parent folder, as in a monorepo
        st = visual.status(self.project, str(self.project), self.node)
        self.assertFalse(st["available"])
        self.assertIn("never installs", st["hint"])

    def test_capture_approve_and_compare(self):
        first = visual.capture(self.project, JOB, None, self.node)
        self.assertEqual((first["status"], len(first["shots"]), first["diffs"]), ("ok", 8, []))
        self.assertEqual((self.project / ".ipaud" / ".gitignore").read_text().splitlines()[-1], "*")
        self.assertEqual(visual.saved_job(self.project)["routes"], ["/", "/about"])
        info = visual.approve(self.project, first["id"])
        self.assertEqual(len(info["shots"]), 8)
        self.assertEqual(visual.baseline(self.project)["run_id"], first["id"])
        second = visual.capture(self.project, JOB, None, self.node)
        self.assertEqual({d["status"] for d in second["diffs"]}, {"same"})
        self.assertEqual([r["id"] for r in visual.list_runs(self.project)], [second["id"], first["id"]])
        visual.approve(self.project, second["id"])
        leftovers = [p.name for p in visual.lab_dir(self.project).iterdir() if p.name.startswith(".")]
        self.assertEqual(leftovers, [])

    def test_image_paths_are_only_names_the_lab_wrote(self):
        run = visual.capture(self.project, JOB, None, self.node)
        visual.approve(self.project, run["id"])
        self.assertIsNotNone(visual.image_path(self.project, run["id"], "shots", "root__390__light.png"))
        self.assertIsNotNone(visual.image_path(self.project, "baseline", "shots", "about__1440__dark.png"))
        for args in [(run["id"], "shots", "../run.json"), (run["id"], "shots", "x.png"), ("baseline", "diff", "root__390__light.png"),
                     ("nope", "shots", "root__390__light.png"), (run["id"], "run.json", "root__390__light.png")]:
            with self.subTest(args=args):
                self.assertIsNone(visual.image_path(self.project, *args))

    def test_failed_capture_is_recorded_not_hidden(self):
        broken = self.tmp / "broken-node"
        broken.write_text(f"#!{sys.executable}\nimport sys\nsys.stderr.write('boom: no browser')\nsys.exit(1)\n")
        broken.chmod(0o755)
        run = visual.capture(self.project, JOB, None, str(broken))
        self.assertEqual((run["status"], run["error"]), ("error", "boom: no browser"))
        with self.assertRaises(visual.CaptureError):
            visual.approve(self.project, run["id"])

    def test_old_runs_are_pruned_and_links_refused(self):
        ids = [visual.capture(self.project, {**JOB, "routes": ["/"], "viewports": [390], "themes": ["light"]}, None,
                              self.node)["id"] for _ in range(visual.KEEP_RUNS + 2)]
        self.assertEqual([r["id"] for r in visual.list_runs(self.project)], ids[::-1][:visual.KEEP_RUNS])
        other = self.tmp / "elsewhere"
        other.mkdir()
        os.symlink(other, self.tmp / "app2")
        p2 = self.tmp / "p2"
        (p2 / ".ipaud").mkdir(parents=True)
        os.symlink(other, p2 / ".ipaud" / "lab")
        with self.assertRaises(visual.CaptureError):
            visual.capture(p2, JOB, str(self.tmp), self.node)


PLAYWRIGHT = os.environ.get("IPAUD_TEST_PLAYWRIGHT_DIR")


def _lan_ip():
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # no packet is sent for UDP connect
            ip = s.getsockname()[0]
        except OSError:
            return None
    return None if ip.startswith("127.") else ip
SITE = """<!doctype html><html><head><meta name="viewport" content="width=device-width"><style>
.btn:focus{outline:none} .spin{width:9px;height:9px;animation:r 1s infinite} @keyframes r{to{opacity:0}}
.wide{width:900px;height:4px} .tiny{font-size:10px}</style>
<link rel="stylesheet" href="https://fonts.example.invalid/x.css"></head>
<body><h1>%s</h1><button class="btn">Buy</button><div class="spin"></div><div class="wide"></div><p class="tiny">x</p></body></html>"""


# Eight focus indicators: a pale outline (fails 3:1), a blue ring with a white offset
# (passes) and a blue outline whose text fades through a transition on focus (passes; its
# text fails once the transition ends) are measured. Not measurable: a background tint only, an outline over a
# gradient, the browser's default ring, a soft glow, and a field whose pale ring is
# there at rest (focus only changes its border).
FOCUS_SITE = """<!doctype html><html><head><style>
body{background:#fff} button,a{display:inline-block;margin:8px}
.pale:focus{outline:2px solid #ddd}
.ring:focus{outline:none;box-shadow:0 0 0 2px #fff,0 0 0 4px #2563eb}
.tint:focus{outline:none;background:#ffe}
.img{background-image:linear-gradient(#000,#333);padding:8px} .over:focus{outline:2px solid #fff}
.glow:focus{outline:none;box-shadow:0 0 8px 2px #ddd}
.field{box-shadow:0 0 0 1px #ccc;border:1px solid #999} .field:focus{outline:none;border-color:#00f}
.dim{background:#fff;color:#000;transition:color .2s} .dim:focus{outline:2px solid #2563eb;color:#bbb}
</style></head><body><button class="pale">One</button><a class="ring" href="#x">Two</a>
<button class="tint">Three</button><div class="img"><button class="over">Four</button></div>
<button class="plain">Five</button><button class="glow">Six</button><input class="field" value="Seven">
<button class="dim">Eight</button></body></html>"""

# Hover: a colour that fades on hover (fails), a colour that fades through a transition
# (fails once it ends), a dark hover (passes), a disabled button (not judged) and a hidden
# link (not hovered); a link with no class, named by its text, fails.
HOVER_SITE = """<!doctype html><html><head><style>
body{background:#fff} a,button{display:inline-block;margin:8px;color:#000;background:#fff;border:1px solid #000}
.fade:hover{color:#ccc} .slow{transition:color .2s} .slow:hover{color:#ddd} .dark:hover{color:#fff;background:#000}
.off:hover{color:#eee}
</style></head><body><button class="fade">One</button><a class="slow" href="#x">Two</a><button class="dark">Three</button>
<button class="off" disabled>Four</button><a href="#y" style="display:none">Five</a>
<a href="#z" style="transition:none">Six</a><style>a[href="#z"]:hover{color:#bbb}</style></body></html>"""


# Focus not obscured: a link inside a fixed banner (clear), a button entirely under the
# banner (hidden), one half under it (partly), one free (clear), one under an invisible
# click-catcher with a modern-syntax transparent background (clear: it paints nothing), a
# transparent checkbox and an sr-only checkbox styled through a sibling (not judged), and a
# link moved off-screen (counted apart, not failed).
OBSCURED_SITE = """<!doctype html><html><head><style>
body{margin:0;background:#fff} button{position:absolute;height:30px;width:120px}
.banner{position:fixed;top:0;left:0;right:0;height:60px;background:#222;color:#fff;z-index:10}
.under{top:10px;left:300px} .half{top:45px;left:500px} .free{top:200px;left:10px} .ghosted{top:300px;left:10px}
.catcher{position:fixed;top:280px;left:0;width:400px;height:80px;z-index:5;background:oklab(0 0 0 / 0)}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0)} .peer{position:absolute;top:450px;left:10px}
.away{position:absolute;left:-9999px}
.tick{position:absolute;top:400px;left:10px;opacity:0}
</style></head><body><div class="banner">Cookies <a href="#ok" class="ok">OK</a></div>
<button class="under">Under</button><button class="half">Half</button><button class="free">Free</button>
<button class="ghosted">Ghosted</button><div class="catcher"></div><input type="checkbox" class="tick">
<div class="peer"><input type="checkbox" class="sr" id="opt"><span>Opt in</span></div><a class="away" href="#z">Away</a></body></html>"""


# Target size: two 16px icon buttons 2px apart (both fail), a lone 16px button with room
# around it (spaced), a 40px button (passes), a link inside a sentence and a browser-drawn
# checkbox (exempt), a disabled 10px button (not a target), and a 16px radio whose label
# makes the target 24px tall (passes); a drawer moved off the page is not measured; a row of
# small footer links is not a sentence: measured, and far enough apart sideways to pass.
TARGET_SITE = """<!doctype html><html><head><meta name="viewport" content="width=device-width"><style>
body{margin:0;font:16px/1.5 sans-serif} .i{position:absolute;width:16px;height:16px;padding:0;border:0;background:#333}
.a{top:10px;left:10px} .b{top:10px;left:28px} .lone{top:100px;left:150px} .big{position:absolute;top:200px;left:10px;width:40px;height:40px}
.off{position:absolute;top:300px;left:300px;width:10px;height:10px} p{position:absolute;top:350px;left:10px;margin:0}
.box{position:absolute;top:420px;left:10px} .opt{position:absolute;top:500px;left:10px;display:block;height:24px}
.opt input{appearance:none;width:16px;height:16px;margin:4px;background:#333}
</style></head><body><button class="i a"></button><button class="i b"></button><button class="i lone"></button>
<button class="big">Go</button><button class="off" disabled></button><p>Read the <a href="#t">terms</a> first.</p>
<input type="checkbox" class="box"><label class="opt"><input type="radio" name="r" class="pick"> Pick</label>
<nav style="position:absolute;left:-9999px;font:10px/1 sans-serif"><a href="#1">One</a><a href="#2">Two</a></nav>
<footer style="position:absolute;top:600px;left:10px;font:10px/1 sans-serif"><a href="#p">Privacy</a> <a href="#c">Cookies</a></footer>
<fieldset disabled style="position:absolute;top:700px;left:10px"><button class="i" style="position:static"></button><button class="i" style="position:static"></button></fieldset>
</body></html>"""


# Text contrast at rest: two pale paragraphs (fail, grouped), large grey heading (passes at
# 3:1), black paragraph and white text over an opaque dark gradient (pass); gradient-filled
# text, text over a background image, a
# disabled button, text inside a disabled button, white hero text over a sibling <img>,
# transparent-filled text and text with a shadow are not judged; visually hidden text is
# not counted. The dark theme fails on its own palette.
TEXT_SITE = """<!doctype html><html><head><style>
body{background:#fff;color:#000;font:16px sans-serif} .muted{color:#999} h1{color:#888;font-size:32px;font-weight:400}
.grad{background:linear-gradient(#000,#333);-webkit-background-clip:text;background-clip:text;color:transparent}
.hero{background-image:linear-gradient(#000,#222);color:#fff} button{color:#ccc;background:#fff}
.photo{position:relative;height:60px} .photo img{position:absolute;inset:0;width:100%;height:100%} .photo b{position:relative;color:#fff}
.fillnone{color:#000;-webkit-text-fill-color:transparent} .shadow{color:#fff;text-shadow:0 0 3px #000}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0)}
@media (prefers-color-scheme:dark){body{background:#111;color:#eee} .muted{color:#555}}
</style></head><body><h1>Title</h1><p class="muted">Note one</p><p class="muted">Note two</p><p>Body copy</p>
<span class="grad">Shiny</span><div class="hero">Over a gradient</div>
<div style="background-image:url(data:image/gif;base64,R0lGODlhAQABAAAAACw=)">Over an image</div><button disabled>Off</button><span class="sr">Hidden</span>
<button disabled><span>Inner</span></button><div class="photo"><img alt="" src="data:,"><b>On photo</b></div>
<i class="fillnone">Clear</i><em class="shadow">Shadowed</em>
</body></html>"""


# Patterns of real pages: a dotted, ruled paper background (texture: text is judged against
# the paper), a hard-striped gradient the text crosses in part (not judged), large text at
# 2.99:1 against 3:1 (fails, and reads 2.9), a section revealed on scroll that only shows once
# it is well inside the screen (measured after the capture scrolls), tiny visually hidden
# text (not tiny-text), an organic blob (one radius value; a pill Chrome writes as 3.35544e+07px
# is not one), 50 links (walked to the end).
# Not judged either: text over a large default-shaped (elliptical) radial blob, over a thin
# strip repeated only across, and over a red-to-green blend whose dark middle it fails.
PAPER_SITE = ("""<!doctype html><html><head><style>
body{margin:0;font:16px sans-serif;color:#000;background-color:#fff;background-size:100% 100%,22px 22px;
 background-image:linear-gradient(90deg,transparent 0 36px,rgba(240,100,46,.22) 0 37.5px,transparent 0),
 radial-gradient(circle,rgba(24,24,23,.5) 1px,transparent 1.4px)}
.muted{color:#767676} .stripes{background:linear-gradient(90deg,#000 0 50%,#fff 50% 100%);color:#777}
.big{font-size:32px;color:#959595} .blob{width:80px;height:80px;background:#eee;border-radius:30px 50px 40px 20px/20px 40px 50px 30px}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0);font-size:10px}
.reveal{opacity:0;transition:opacity .3s} .reveal.in{opacity:1} .late{color:#aaa}
.spot{height:700px;background:#fff radial-gradient(rgba(0,0,0,.9) 100px,transparent 100.4px);color:#000}
.strip{height:40px;background:#fff linear-gradient(#000,#000) 0 0/100% 4px repeat-x;color:#000}
.rg{background:linear-gradient(90deg,#f00,#0f0);color:#141414}
</style></head><body><p class="muted">Quiet note</p><div class="stripes">Striped</div><h2 class="big">Large grey</h2>
<div class="blob"></div><b style="border-radius:calc(infinity * 1px)">Pill</b><span class="sr">Skip</span><div class="spot">On a spot</div><div class="strip">Under a strip</div>
<div class="rg">Red to green</div><nav>"""
              + "".join(f'<a href="#l{i}">L{i}</a> ' for i in range(50))
              + """</nav><div style="height:2400px"></div><section class="reveal"><p class="late">Late note</p></section>
<div style="height:900px"></div><script>
const io = new IntersectionObserver((es) => es.forEach((e) => e.isIntersecting && e.target.classList.add("in")),
  { rootMargin: "0px 0px -28% 0px" });
document.querySelectorAll(".reveal").forEach((el) => io.observe(el));
</script></body></html>""")


# Text spacing: a 20px-tall clipped button whose one line grows past it (fails), a roomy
# clipped card (passes), a box already cutting its text (not counted) and visually hidden
# text (skipped). Transitions on every property do not delay the override or its removal.
SPACING_SITE = """<!doctype html><html><head><style>
body{font:16px/1 sans-serif;letter-spacing:0;transition:all 1s} .btn{display:block;height:20px;overflow:hidden;width:200px;transition:all 1s}
.card{height:200px;overflow:hidden;width:300px} .full{height:20px;overflow:hidden;width:60px}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0)}
</style></head><body><a class="btn" href="#b">Buy now</a><div class="card"><p>Short card text.</p></div>
<div class="full">A long sentence that never fitted in this box at all</div><span class="sr">Hidden</span></body></html>"""


# Keyboard traps: a widget that wraps Tab between its two buttons and ignores Escape (fails),
# and a dialog that wraps Tab but lets go on Escape (passes). A frame with five buttons and a
# shadow-DOM widget are walked through, not taken for loops.
TRAP_JS = """<script>
const m = document.getElementById("m");
m.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && m.dataset.esc) { m.remove(); document.activeElement.blur(); return; }
  if (e.key !== "Tab") return;
  const b = [...m.querySelectorAll("button")];
  e.preventDefault();
  b[(b.indexOf(document.activeElement) + 1) % b.length].focus();
});
</script>"""
FRAMES_SITE = ('<!doctype html><html><body><button class="a">A</button>'
               '<iframe title="f" srcdoc="<button>1</button><button>2</button><button>3</button><button>4</button><button>5</button>">'
               '</iframe><x-step></x-step><button class="b">B</button><script>customElements.define("x-step", class extends '
               'HTMLElement { connectedCallback() { this.attachShadow({mode: "open"}).innerHTML = "<button>-</button><button>+</button>"; } });'
               '</script></body></html>')
TRAP_SITE = ('<!doctype html><html><body><button class="before">Before</button>'
             '<div id="m"{esc}><button class="in1">In 1</button><button class="in2">In 2</button></div>'
             '<button class="after">After</button>' + TRAP_JS + '</body></html>')


@unittest.skipUnless(PLAYWRIGHT, "set IPAUD_TEST_PLAYWRIGHT_DIR to a folder with node_modules/playwright")
class RealCapture(unittest.TestCase):
    def test_keyboard_traps_fail_unless_escape_lets_go(self):
        with tempfile.TemporaryDirectory() as tmp:
            site, project = Path(tmp) / "site", Path(tmp) / "app"
            site.mkdir()
            project.mkdir()
            (site / "trap.html").write_text(TRAP_SITE.replace("{esc}", ""))
            (site / "dialog.html").write_text(TRAP_SITE.replace("{esc}", ' data-esc="1"'))
            (site / "index.html").write_text(FOCUS_SITE)
            (site / "frames.html").write_text(FRAMES_SITE)
            SimpleHTTPRequestHandler.log_message = lambda *a: None
            srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(site)))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                run = visual.capture(project, {"base_url": f"http://127.0.0.1:{srv.server_address[1]}",
                                               "routes": ["/trap.html", "/dialog.html", "/", "/frames.html"], "viewports": [1440],
                                               "themes": ["light"]}, PLAYWRIGHT, None)
                rows = {c["route"]: c for c in run["checks"] if c["check"] == "keyboard-trap"}
                trap, dialog, plain = rows["/trap.html"], rows["/dialog.html"], rows["/"]
                self.assertEqual((trap["status"], trap["rule_id"]), ("fail", None))
                self.assertEqual(trap["items"], ["button.in1 (loop of 2)"])
                self.assertIn("Escape does not let it go", trap["detail"])
                self.assertEqual(dialog["status"], "pass")
                self.assertIn("Escape lets it go", dialog["detail"])
                self.assertEqual(plain["status"], "pass")
                self.assertIn("Tab went through 8 elements and left the page", plain["detail"])
                frames = rows["/frames.html"]
                self.assertEqual(frames["status"], "pass")
                self.assertIn("Tab went through 9 elements and left the page", frames["detail"])
                fv = next(c for c in run["checks"] if c["check"] == "focus-visible" and c["route"] == "/frames.html")
                self.assertIn("2 elements reached with Tab", fv["detail"])
                self.assertIn("7 inside a frame or shadow root (not read)", fv["detail"])
            finally:
                srv.shutdown()
                srv.server_close()

    def test_real_page_patterns_are_read_as_a_person_sees_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            site, project = Path(tmp) / "site", Path(tmp) / "app"
            site.mkdir()
            project.mkdir()
            (site / "index.html").write_text(PAPER_SITE)
            SimpleHTTPRequestHandler.log_message = lambda *a: None
            srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(site)))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                run = visual.capture(project, {"base_url": f"http://127.0.0.1:{srv.server_address[1]}",
                                               "routes": ["/", "/missing.html"], "viewports": [390, 1440],
                                               "themes": ["light"]}, PLAYWRIGHT, None)
                missing = [s for s in run["shots"] if s["route"] == "/missing.html"]
                self.assertTrue(missing and all(s["status"] == "error" and "HTTP 404" in s["error"] for s in missing))
                row = {c["check"]: c for c in run["checks"] if c["route"] == "/" and c.get("viewport") in (390, 1440)
                       and (c["check"] != "tiny-text" or c["viewport"] == 390)}
                tc = row["text-contrast"]
                self.assertEqual(tc["status"], "fail")
                self.assertIn("h2.big 2.9:1 (needs 3:1)", tc["items"])
                self.assertIn("p.late 2.3:1 (needs 4.5:1)", tc["items"])
                self.assertNotIn("p.muted", " ".join(tc["items"]))
                self.assertIn("4 not judged (4 over a gradient it passes only in part)", tc["detail"])
                self.assertEqual(row["tiny-text"]["status"], "pass")
                self.assertIn("1 distinct rendered corner radii", row["radius-scale"]["detail"])
                self.assertIn("Tab went through 50 elements and left the page", row["keyboard-trap"]["detail"])
            finally:
                srv.shutdown()
                srv.server_close()

    def test_text_spacing_override_finds_clipped_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            site, project = Path(tmp) / "site", Path(tmp) / "app"
            site.mkdir()
            project.mkdir()
            (site / "index.html").write_text(SPACING_SITE)
            SimpleHTTPRequestHandler.log_message = lambda *a: None
            srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(site)))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                run = visual.capture(project, {"base_url": f"http://127.0.0.1:{srv.server_address[1]}", "routes": ["/"],
                                               "viewports": [390], "themes": ["light"]}, PLAYWRIGHT, None)
                sp = next(c for c in run["checks"] if c["check"] == "text-spacing")
                self.assertEqual((sp["status"], sp["rule_id"]), ("fail", None))
                self.assertEqual(sp["items"], ["a.btn cuts its text"])
                self.assertEqual(sp["targets"][0]["classes"], ["btn"])
                self.assertIn("3 clipping containers with text read", sp["detail"])
                self.assertIn("1 cut text that fitted before; 1 already cut before", sp["detail"])
                self.assertNotIn("could not be removed", sp["detail"])  # later checks see the page's own spacing
            finally:
                srv.shutdown()
                srv.server_close()

    def test_resting_text_contrast_is_measured_page_wide(self):
        with tempfile.TemporaryDirectory() as tmp:
            site, project = Path(tmp) / "site", Path(tmp) / "app"
            site.mkdir()
            project.mkdir()
            (site / "index.html").write_text(TEXT_SITE)
            SimpleHTTPRequestHandler.log_message = lambda *a: None
            srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(site)))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                run = visual.capture(project, {"base_url": f"http://127.0.0.1:{srv.server_address[1]}", "routes": ["/"],
                                               "viewports": [390, 1440], "themes": ["light", "dark"]}, PLAYWRIGHT, None)
                rows = {c["theme"]: c for c in run["checks"] if c["check"] == "text-contrast"}
                self.assertEqual(sorted(rows), ["dark", "light"])
                self.assertTrue(all(c["viewport"] == 1440 and c["rule_id"] is None for c in rows.values()))
                light, dark = rows["light"], rows["dark"]
                self.assertEqual(light["status"], "fail")
                self.assertEqual(light["items"], ["p.muted 2.8:1 (needs 4.5:1) x2"])
                self.assertEqual([t["classes"] for t in light["targets"]], [["muted"], ["muted"]])
                self.assertIn("5 text elements measured at rest; 2 below", light["detail"])
                self.assertIn("7 not judged (2 disabled, 1 gradient-filled, 1 over an image, 1 over something painted "
                              "that is not its ancestor, 1 transparent text, 1 with a text shadow)", light["detail"])
                self.assertEqual(dark["items"], ["p.muted 2.5:1 (needs 4.5:1) x2"])
            finally:
                srv.shutdown()
                srv.server_close()

    def test_small_pointer_targets_without_spacing_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            site, project = Path(tmp) / "site", Path(tmp) / "app"
            site.mkdir()
            project.mkdir()
            (site / "index.html").write_text(TARGET_SITE)
            SimpleHTTPRequestHandler.log_message = lambda *a: None
            srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(site)))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                run = visual.capture(project, {"base_url": f"http://127.0.0.1:{srv.server_address[1]}", "routes": ["/"],
                                               "viewports": [390, 1440], "themes": ["light", "dark"]}, PLAYWRIGHT, None)
                rows = [c for c in run["checks"] if c["check"] == "target-size"]
                self.assertEqual([(c["viewport"], c["theme"]) for c in rows], [(390, "light")])
                t = rows[0]
                self.assertEqual((t["status"], t["rule_id"]), ("fail", None))
                self.assertEqual(t["items"], ["button.i.a 16x16 (next to button.i.b)", "button.i.b 16x16 (next to button.i.a)"])
                self.assertEqual([x["classes"] for x in t["targets"]], [["i", "a"], ["i", "b"]])
                self.assertIn("7 pointer targets measured; 2 under 24x24px", t["detail"])
                self.assertIn("3 undersized but spaced enough", t["detail"])  # the lone button, both footer links
                self.assertIn("2 exempt", t["detail"])
            finally:
                srv.shutdown()
                srv.server_close()

    def test_focused_elements_hidden_by_other_content_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            site, project = Path(tmp) / "site", Path(tmp) / "app"
            site.mkdir()
            project.mkdir()
            (site / "index.html").write_text(OBSCURED_SITE)
            SimpleHTTPRequestHandler.log_message = lambda *a: None
            srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(site)))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                run = visual.capture(project, {"base_url": f"http://127.0.0.1:{srv.server_address[1]}", "routes": ["/"],
                                               "viewports": [1440], "themes": ["light"]}, PLAYWRIGHT, None)
                o = next(c for c in run["checks"] if c["check"] == "focus-obscured")
                self.assertEqual((o["status"], o["rule_id"]), ("fail", None))
                self.assertEqual(o["items"], ["button.under hidden by div.banner"])
                self.assertEqual(o["targets"][0]["classes"], ["under"])
                self.assertIn("5 focused elements hit-tested; 1 entirely hidden", o["detail"])
                self.assertIn("1 partly hidden", o["detail"])
                self.assertIn("1 outside the viewport", o["detail"])
                self.assertIn("2 not judged", o["detail"])
            finally:
                srv.shutdown()
                srv.server_close()

    def test_focus_indicators_are_measured_against_what_is_behind_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            site, project = Path(tmp) / "site", Path(tmp) / "app"
            site.mkdir()
            project.mkdir()
            (site / "index.html").write_text(FOCUS_SITE)
            SimpleHTTPRequestHandler.log_message = lambda *a: None
            srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(site)))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                run = visual.capture(project, {"base_url": f"http://127.0.0.1:{srv.server_address[1]}", "routes": ["/"],
                                               "viewports": [1440], "themes": ["light"]}, PLAYWRIGHT, None)
                fc = next(c for c in run["checks"] if c["check"] == "focus-contrast")
                self.assertEqual((fc["status"], fc["rule_id"]), ("fail", "DK_FOCUS_OUTLINE_REMOVED"))
                self.assertEqual(fc["items"], ["button.pale outline 1.3:1"])
                self.assertEqual(fc["targets"][0]["classes"], ["pale"])
                self.assertIn("3 focus indicators measured", fc["detail"])
                self.assertIn("5 not measurable", fc["detail"])
                focus = next(c for c in run["checks"] if c["check"] == "state-contrast" and c["state"] == "focus")
                self.assertEqual((focus["status"], focus["rule_id"]), ("fail", None))
                self.assertEqual(focus["items"], ["button.dim 1.9:1 focused"])
                self.assertIn("7 controls focused with text measured; 1 below", focus["detail"])  # one over an opaque gradient
                self.assertIn("1 not judged", focus["detail"])  # an input's value
            finally:
                srv.shutdown()
                srv.server_close()

    def test_hovered_controls_are_measured_after_their_transitions(self):
        with tempfile.TemporaryDirectory() as tmp:
            site, project = Path(tmp) / "site", Path(tmp) / "app"
            site.mkdir()
            project.mkdir()
            (site / "index.html").write_text(HOVER_SITE)
            SimpleHTTPRequestHandler.log_message = lambda *a: None
            srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(site)))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                run = visual.capture(project, {"base_url": f"http://127.0.0.1:{srv.server_address[1]}", "routes": ["/"],
                                               "viewports": [1440], "themes": ["light", "dark"]}, PLAYWRIGHT, None)
                hover = [c for c in run["checks"] if c["check"] == "state-contrast" and c["state"] == "hover"]
                self.assertEqual([c["theme"] for c in hover], ["light", "dark"])
                h = hover[0]
                self.assertEqual((h["status"], h["rule_id"]), ("fail", None))
                self.assertEqual(h["items"], ["button.fade 1.6:1 hovered, 21.0:1 at rest", "a.slow 1.3:1 hovered, 21.0:1 at rest",
                                              'a "Six" 1.9:1 hovered, 21.0:1 at rest'])
                self.assertEqual([t["classes"] for t in h["targets"]], [["fade"], ["slow"], []])
                self.assertIn("4 controls hovered with text measured; 3 below", h["detail"])
                self.assertIn("1 not judged", h["detail"])
                self.assertNotIn("could not", h["detail"])
            finally:
                srv.shutdown()
                srv.server_close()

    def test_checks_find_planted_defects_and_diff_sees_a_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            site, project = Path(tmp) / "site", Path(tmp) / "app"
            site.mkdir()
            project.mkdir()
            (site / "index.html").write_text(SITE % "One")
            srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(site)))
            SimpleHTTPRequestHandler.log_message = lambda *a: None
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                job = {"base_url": f"http://127.0.0.1:{srv.server_address[1]}", "routes": ["/"],
                       "viewports": [390, 1440], "themes": ["light"]}
                first = visual.capture(project, job, PLAYWRIGHT, None)
                self.assertEqual(first["status"], "ok", first.get("error"))
                failed = {c["check"] for c in first["checks"] if c["status"] == "fail"}
                self.assertEqual(failed, {"overflow", "tiny-text", "focus-visible", "reduced-motion"})
                self.assertGreater(first["blocked_requests"], 0)
                visual.approve(project, first["id"])
                same = visual.capture(project, job, PLAYWRIGHT, None)
                self.assertEqual({d["status"] for d in same["diffs"]}, {"same"})
                (site / "index.html").write_text(SITE % "Two, longer heading")
                changed = visual.capture(project, job, PLAYWRIGHT, None)
                self.assertEqual({d["status"] for d in changed["diffs"]}, {"changed"})
                names = [d["name"] for d in changed["diffs"]]
                self.assertIsNotNone(visual.image_path(project, changed["id"], "diff", names[0]))
            finally:
                srv.shutdown()
                srv.server_close()

    def test_similar_routes_get_distinct_screenshots(self):
        with tempfile.TemporaryDirectory() as tmp:
            site, project = Path(tmp) / "site", Path(tmp) / "app"
            (site / "a" / "b").mkdir(parents=True)
            (site / "a-b").mkdir()
            project.mkdir()
            (site / "a" / "b" / "index.html").write_text("<h1>one</h1>")
            (site / "a-b" / "index.html").write_text("<h1>two</h1>")
            srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(site)))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                run = visual.capture(project, {"base_url": f"http://127.0.0.1:{srv.server_address[1]}",
                                               "routes": ["/a/b/", "/a-b/"], "viewports": [390], "themes": ["light"]},
                                     PLAYWRIGHT, None)
                names = [s["name"] for s in run["shots"]]
                self.assertEqual(len(set(names)), 2, names)
                self.assertTrue(all(visual.SHOT_NAME.fullmatch(n) for n in names))
            finally:
                srv.shutdown()
                srv.server_close()

    def test_redirects_websockets_and_fetches_never_leave_the_machine(self):
        ip = _lan_ip()
        if ip is None:
            self.skipTest("no non-loopback address to play the external host")
        hits = []

        class External(SimpleHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                self.send_response(200)
                self.end_headers()

            def log_message(self, *a):
                pass

        ext = ThreadingHTTPServer(("0.0.0.0", 0), External)
        out = f"http://{ip}:{ext.server_address[1]}"

        class Local(SimpleHTTPRequestHandler):
            def do_GET(self):
                if self.path.startswith("/go"):
                    self.send_response(302)
                    self.send_header("Location", f"{out}/redirected")
                    self.end_headers()
                    return
                body = (f'<h1>x</h1><script>try{{new WebSocket("{out.replace("http", "ws")}/ws")}}catch(e){{}}'
                        f'fetch("{out}/fetch").catch(()=>{{}})</script><img src="{out}/img.png">').encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        local = ThreadingHTTPServer(("127.0.0.1", 0), Local)
        for srv in (ext, local):
            threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                run = visual.capture(Path(tmp), {"base_url": f"http://127.0.0.1:{local.server_address[1]}",
                                                 "routes": ["/", "/go"], "viewports": [390], "themes": ["light"]},
                                     PLAYWRIGHT, None)
            self.assertNotEqual(run["status"], "error", run.get("error"))
            self.assertEqual(hits, [])
            self.assertGreater(run["blocked_requests"], 0)
        finally:
            for srv in (ext, local):
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
