"""Component Lab: Storybook story index, capture space, API, and a real
capture of a simulated Storybook (the preview's body classes and index.json)."""
import json
import os
import sys
import tempfile
import threading
import unittest
from functools import partial
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from helpers import KIT

sys.path.insert(0, str(KIT / "lab"))
import components  # noqa: E402
import evidence  # noqa: E402
import visual  # noqa: E402

PLAYWRIGHT = os.environ.get("IPAUD_TEST_PLAYWRIGHT_DIR")
INDEX = {"v": 5, "entries": {
    "button--primary": {"id": "button--primary", "title": "Button", "name": "Primary", "type": "story",
                        "importPath": "./src/components/Button.stories.tsx"},
    "button--docs": {"id": "button--docs", "title": "Button", "name": "Docs", "type": "docs"},
    "card--glass": {"id": "card--glass", "title": "Card", "name": "Glass\x1b[2J", "type": "story",
                    "importPath": "./src/Card.stories.tsx\n"},
    "bad": {"id": "../etc", "title": "x", "name": "y", "type": "story"},
    "broken--story": {"id": "broken--story", "title": "Broken", "name": "Story", "type": "story"},
}}
# Storybook's preview adds sb-show-main once a story renders, sb-show-errordisplay when it throws.
IFRAME = """<!doctype html><html><body><div id="storybook-root"></div>
<div id="error-message"></div>
<script>
const id = new URLSearchParams(location.search).get("id");
setTimeout(() => {
  if (id === "broken--story") {
    document.getElementById("error-message").textContent = "TypeError: props.items is undefined";
    document.body.classList.add("sb-show-errordisplay");
  } else {
    document.getElementById("storybook-root").innerHTML =
      '<button class="btn" style="transition: all .2s">Story ' + id + '</button>';
    document.body.classList.add("sb-show-main");
  }
}, 300);
</script></body></html>"""


def serve(handler) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def fake_storybook(tmp: Path, index=INDEX, name="index.json") -> ThreadingHTTPServer:
    (tmp / name).write_text(json.dumps(index))
    (tmp / "iframe.html").write_text(IFRAME)
    SimpleHTTPRequestHandler.log_message = lambda *a: None
    return serve(partial(SimpleHTTPRequestHandler, directory=str(tmp)))


class StoryIndex(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def base(self, srv):
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_address[1]}"

    def test_index_json_lists_stories_only_with_clean_text(self):
        r = components.stories({"base_url": self.base(fake_storybook(self.tmp))})
        self.assertEqual(r["index"], "/index.json")
        self.assertEqual([s["id"] for s in r["stories"]], ["button--primary", "card--glass", "broken--story"])
        self.assertEqual(r["stories"][1]["name"], "Glass[2J")  # control characters stripped
        self.assertEqual([s["import_path"] for s in r["stories"]], ["./src/components/Button.stories.tsx", "", ""])
        self.assertFalse(r["truncated"])

    def test_storybook_6_stories_json_is_the_fallback(self):
        v3 = {"v": 3, "stories": {"a--b": {"id": "a--b", "title": "A", "name": "B"}}}
        r = components.stories({"base_url": self.base(fake_storybook(self.tmp, v3, "stories.json"))})
        self.assertEqual((r["index"], [s["id"] for s in r["stories"]]), ("/stories.json", ["a--b"]))

    def test_refusals(self):
        with self.assertRaisesRegex(visual.CaptureError, "localhost"):
            components.stories({"base_url": "http://example.com:6006"})
        with self.assertRaisesRegex(visual.CaptureError, "no story index"):
            components.stories({"base_url": self.base(serve(partial(SimpleHTTPRequestHandler, directory=str(self.tmp))))})
        (self.tmp / "x").mkdir()
        (self.tmp / "x" / "index.json").write_text("<html>")
        with self.assertRaisesRegex(visual.CaptureError, "not JSON"):
            components.stories({"base_url": self.base(serve(partial(SimpleHTTPRequestHandler, directory=str(self.tmp / "x"))))})
        srv = fake_storybook(self.tmp)
        with mock.patch.object(components, "MAX_INDEX_BYTES", 10), \
                self.assertRaisesRegex(visual.CaptureError, "over"):
            components.stories({"base_url": self.base(srv)})
        with mock.patch.object(components, "MAX_STORIES", 1):
            self.assertTrue(components.stories({"base_url": f"http://127.0.0.1:{srv.server_address[1]}"})["truncated"])
        class NoGet(BaseHTTPRequestHandler):  # answers 501 to everything
            def log_message(self, *a):
                pass
        port = self.base(serve(NoGet)).rsplit(":", 1)[1]
        with self.assertRaisesRegex(visual.CaptureError, "could not reach|answered"):
            components.stories({"base_url": f"http://127.0.0.1:{port}"})

    def test_redirects_are_not_followed(self):
        class Redirect(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", "http://example.com/index.json")
                self.end_headers()

            def log_message(self, *a):
                pass
        with self.assertRaisesRegex(visual.CaptureError, "302"):
            components.stories({"base_url": self.base(serve(Redirect))})

    def test_a_drip_fed_index_hits_the_total_deadline(self):
        class Drip:
            def read(self, n):
                return b"x"
        with self.assertRaisesRegex(visual.CaptureError, "took over"):
            components._read_capped(Drip(), deadline=0)

    def test_base_url_is_scheme_host_port_and_path_only(self):
        for bad in ("http://localhost:6006?x=", "http://localhost:6006#a", "http://localhost:1/\nx",
                    "http://localhost:1/a b", "http://localhost:1\\x"):
            with self.subTest(bad=bad), self.assertRaises(visual.CaptureError):
                components.stories({"base_url": bad})

    def test_capture_refuses_ids_missing_from_the_index(self):
        base = self.base(fake_storybook(self.tmp))
        with mock.patch.object(visual, "capture") as cap, \
                self.assertRaisesRegex(visual.CaptureError, "not in the story index: ghost--story"):
            components.capture(self.tmp, {"base_url": base, "stories": ["button--primary", "ghost--story"]},
                               None, None)
        cap.assert_not_called()

    def test_component_names_tie_story_files_to_component_files(self):
        for path, name in [("./src/Button.stories.tsx", "button"), ("src/Button/index.tsx", "button"),
                           ("Button.module.css", "button"), ("src/button-group/ButtonGroup.vue", "buttongroup"),
                           ("src/card/styles.css", "card"), ("", ""), ("index.ts", ""),
                           ("./src/index.stories.ts", ""), ("../index.ts", ""), ("src/components/styles.css", ""),
                           ("x/" * 200 + "Button.tsx", ""), ("src/Cafe\u0301.tsx", "caf\u00e9")]:
            with self.subTest(path=path):
                self.assertEqual(components.component_name(path), name)
        self.assertEqual(components.story_component({"import_path": "", "title": "Components/Glass Card"}), "glasscard")
        self.assertEqual(components.story_component("planted"), "")

    def test_story_ids_become_storybook_routes(self):
        body = components.job_body({"stories": ["button--primary"]})
        self.assertEqual(body["routes"], ["/iframe.html?id=button--primary&viewMode=story"])
        self.assertEqual(components.saved_stories(body), ["button--primary"])
        for bad in ([], ["x"] * 31, ["../x"], ["Button--Primary"], [3], "button--primary"):
            with self.subTest(bad=bad), self.assertRaises(visual.CaptureError):
                components.job_body({"stories": bad})


class Spaces(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name).resolve()

    def fake_run(self, space):
        root = visual._ensure_space(self.project, space)
        run = root / "runs" / "20991231T235959000Z-deadbeef"
        (run / "shots").mkdir(parents=True)
        (run / "shots" / "x-00000000__390__light.png").write_bytes(b"png")
        (run / "run.json").write_text(json.dumps({"shots": [{"name": "x-00000000__390__light.png", "status": "ok"}]}))
        return run.name

    def test_approving_stories_leaves_the_pages_baseline_alone(self):
        pages = self.fake_run("")
        visual.approve(self.project, pages)
        stories = self.fake_run("components")
        visual.approve(self.project, stories, "components")
        self.assertEqual(visual.baseline(self.project)["run_id"], pages)
        self.assertTrue((visual.lab_dir(self.project) / "components" / "baseline" / "baseline.json").is_file())
        self.assertIsNotNone(visual.image_path(self.project, "baseline", "shots", "x-00000000__390__light.png", "components"))

    def test_a_linked_or_unknown_space_is_refused(self):
        visual._ensure_lab_dir(self.project)
        elsewhere = self.project / "elsewhere"
        elsewhere.mkdir()
        (visual.lab_dir(self.project) / "components").symlink_to(elsewhere)
        for call in (lambda: visual.list_runs(self.project, "components"),
                     lambda: visual.approve(self.project, "x", "components"),
                     lambda: visual.space_dir(self.project, "../x")):
            with self.assertRaises(visual.CaptureError):
                call()
        (visual.lab_dir(self.project) / "components").unlink()
        (visual.lab_dir(self.project) / "components").write_text("not a folder")
        for call in (lambda: visual.list_runs(self.project, "components"),
                     lambda: visual._ensure_space(self.project, "components")):
            with self.assertRaises(visual.CaptureError):
                call()


@unittest.skipUnless(PLAYWRIGHT, "set IPAUD_TEST_PLAYWRIGHT_DIR to a folder with node_modules/playwright")
class RealStorybookCapture(unittest.TestCase):
    def test_stories_render_get_checked_and_a_broken_story_says_why(self):
        with tempfile.TemporaryDirectory() as sb, tempfile.TemporaryDirectory() as proj:
            srv = fake_storybook(Path(sb))
            self.addCleanup(srv.server_close)
            self.addCleanup(srv.shutdown)
            project = Path(proj).resolve()
            run = components.capture(project, {"base_url": f"http://127.0.0.1:{srv.server_address[1]}",
                                               "stories": ["button--primary", "broken--story"],
                                               "viewports": [390], "themes": ["light"]}, PLAYWRIGHT, None)
            self.assertEqual(run["status"], "partial", run.get("error"))
            shots = {components.ROUTE.fullmatch(s["route"]).group(1): s for s in run["shots"]}
            self.assertEqual(shots["button--primary"]["status"], "ok")
            self.assertIn("story did not render: TypeError: props.items is undefined", shots["broken--story"]["error"])
            ta = [c for c in run["checks"] if c["check"] == "transition-all"]
            self.assertEqual((ta[0]["status"], ta[0]["targets"][0]["classes"]), ("fail", ["btn"]))
            self.assertEqual(visual.list_runs(project), [])  # pages space untouched
            self.assertEqual(len(visual.list_runs(project, "components")), 1)
            # The run keeps each story's file, so evidence ties the failing story to Button's code.
            self.assertEqual(run["stories"]["button--primary"]["import_path"], "./src/components/Button.stories.tsx")
            (project / "src" / "components").mkdir(parents=True)
            (project / "src" / "components" / "Button.css").write_text(".x { transition: all .2s; }\n")
            scan = {"findings": [{"rule_id": "DK_TRANSITION_ALL", "evidence": [
                {"path": "src/components/Button.css", "line_start": 1, "line_end": 1, "snippet": ""}]}]}
            rec = evidence.attach(project, scan)
            f = rec["findings"][0]
            self.assertEqual((f["status"], f["matched_by"][0]["story"]), ("matched", "button--primary"))
            self.assertEqual(rec["sources"]["story_run"], run["id"])


if __name__ == "__main__":
    unittest.main()
