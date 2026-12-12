import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from helpers import KIT

sys.path.insert(0, str(KIT / "lab"))
import server  # noqa: E402
import tokens as tk  # noqa: E402

THEME_CSS = """\
:root {
  --background: 0 0% 100%;
  --primary: oklch(50% 0.2 250);
  --radius: 0.5rem;
  --shadow-card: 0 1px 2px rgb(0 0 0 / 0.1);
  --font-sans: "Inter", system-ui, sans-serif;
  --duration-fast: 120ms;
  --content: 42rem;
}
/* --commented: red; */
.dark { --background: 240 10% 4%; }
@media (prefers-color-scheme: dark) { :root { --primary: oklch(70% 0.15 250); } }
.card { --pad: 1rem; }
@theme { --color-brand: #0a7cff; }
"""


def make_project(tmp: Path) -> Path:
    (tmp / "src").mkdir()
    (tmp / "src" / "theme.css").write_text(THEME_CSS)
    (tmp / "src" / "later.css").write_text(":root { --radius: 1rem; }\n.b { color: #ff0000; }\n")
    reviews = tmp / ".akos" / "reviews"
    good = reviews / "20261201T100000Z-full-aa11"
    good.mkdir(parents=True)
    (good / "report.md").write_text("# Review\n<script>alert(1)</script>\n")
    (good / "report.json").write_text(json.dumps({"decision": "PASS WITH FIXES", "scores": {"ux": 70}}))
    (good / "metadata.json").write_text(json.dumps({"review_id": good.name, "type": "full", "profile": "balanced"}))
    (reviews / "20261202T100000Z-ux-bb22").mkdir()
    (reviews / ".tmp-review-xyz").mkdir()
    return tmp


class TokenModel(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.project = make_project(Path(self._tmp.name))

    def tearDown(self):
        self._tmp.cleanup()

    def by_key(self):
        return {(t["name"], t["mode"]): t for t in tk.extract(self.project)["tokens"]}

    def test_extracts_global_tokens_with_mode_and_role(self):
        t = self.by_key()
        roles = {k[0]: v["role"] for k, v in t.items() if k[1] == "light"}
        self.assertEqual(roles, {"--background": "color", "--primary": "color", "--radius": "radius",
                                 "--shadow-card": "shadow", "--font-sans": "font", "--duration-fast": "motion",
                                 "--content": "size", "--color-brand": "color"})
        self.assertEqual(t[("--background", "dark")]["value"], "240 10% 4%")
        self.assertIn(("--primary", "dark"), t)  # prefers-color-scheme: dark
        self.assertNotIn(("--pad", "light"), t)  # component scope
        self.assertNotIn(("--commented", "light"), t)
        self.assertEqual(t[("--primary", "light")]["source"], {"path": "src/theme.css", "line": 3})

    def test_later_different_definition_marks_conflict(self):
        t = self.by_key()
        self.assertTrue(t[("--radius", "light")]["conflict"])
        self.assertFalse(t[("--primary", "light")]["conflict"])

    def test_validate_refuses_values_that_escape_a_declaration(self):
        ok = {"name": "--a", "value": "1px", "mode": "light", "role": "size"}
        self.assertEqual(tk.validate([ok]), [ok])
        for bad in ["red; } body { display:none", "a\nb", "`x`", "</style>", "", "x" * 501]:
            with self.subTest(bad=bad), self.assertRaises(tk.ExportError):
                tk.validate([{**ok, "value": bad}])
        for field, value in [("name", "a"), ("name", "--a b"), ("mode", "dim"), ("role", "vibe")]:
            with self.subTest(field=field), self.assertRaises(tk.ExportError):
                tk.validate([{**ok, field: value}])
        with self.assertRaises(tk.ExportError):
            tk.validate([ok, ok])

    def test_render_css_groups_modes_and_roles(self):
        css = tk.render_css([{"name": "--b", "value": "2px", "mode": "light", "role": "radius"},
                             {"name": "--a", "value": "red", "mode": "light", "role": "color"},
                             {"name": "--a", "value": "black", "mode": "dark", "role": "color"}])
        self.assertIn(":root {\n  /* color */\n  --a: red;\n  /* radius */\n  --b: 2px;\n}", css)
        self.assertIn(".dark {\n  /* color */\n  --a: black;\n}", css)

    def test_dark_tokens_follow_the_chosen_style_and_nothing_else(self):
        toks = [{"name": "--a", "value": "red", "mode": "light", "role": "color"},
                {"name": "--a", "value": "black", "mode": "dark", "role": "color"}]
        self.assertIn('\n[data-theme="dark"] {\n  /* color */\n  --a: black;\n}',
                      tk.render_css(toks, '[data-theme="dark"]'))
        media = tk.render_css(toks, "media")
        self.assertIn("@media (prefers-color-scheme: dark) {\n  :root {\n    /* color */\n    --a: black;\n  }\n}", media)
        self.assertNotIn(".dark", media)
        for bad in (".x{} *{color:red}", "[data-theme=dark]", "", None):
            with self.subTest(bad=bad), self.assertRaises(tk.ExportError):
                tk.render_css(toks, bad)

    def test_extract_reports_the_projects_dark_convention(self):
        cases = {".dark": ".dark { --bg: #000; }",
                 '[data-theme="dark"]': "html[data-theme='dark'] { --bg: #000; } :root { --x: 1px; }",
                 '[data-mode="dark"]': ':root[data-mode="dark"] { --bg: #000; }',
                 "media": "@media (prefers-color-scheme: dark) { :root { --bg: #000; } }"}
        for style, css in cases.items():
            with self.subTest(style=style):
                (self.project / "src" / "theme.css").write_text(css)
                self.assertEqual(tk.extract(self.project)["dark_style"], style)

    def test_tailwind_v3_theme_points_at_the_variables(self):
        toks = [{"name": "--primary", "value": "222 47% 11%", "mode": "light", "role": "color"},
                {"name": "--primary", "value": "210 40% 98%", "mode": "dark", "role": "color"},
                {"name": "--color-ink", "value": "#111", "mode": "light", "role": "color"},
                {"name": "--ring", "value": "59 130 246", "mode": "light", "role": "color"},
                {"name": "--radius", "value": "0.5rem", "mode": "light", "role": "radius"},
                {"name": "--radius-lg", "value": "1rem", "mode": "light", "role": "radius"},
                {"name": "--shadow-sm", "value": "0 1px 2px #0003", "mode": "light", "role": "shadow"},
                {"name": "--font-sans", "value": "Inter, sans-serif", "mode": "light", "role": "font"},
                {"name": "--duration-fast", "value": "150ms", "mode": "light", "role": "motion"},
                {"name": "--ease-out", "value": "cubic-bezier(0.2, 0, 0, 1)", "mode": "light", "role": "motion"},
                {"name": "--colors-ink", "value": "#222", "mode": "light", "role": "color"},
                {"name": "--h1", "value": "2rem", "mode": "light", "role": "size"},
                {"name": "--overlay", "value": "0 0% 0% / 0.5", "mode": "light", "role": "color"},
                {"name": "--motion-base", "value": "0.2s ease", "mode": "light", "role": "motion"},
                {"name": "--spacing", "value": "4px", "mode": "light", "role": "space"},
                {"name": "--__proto__", "value": "#000", "mode": "light", "role": "color"}]
        js = tk.render_tailwind(toks, '[data-theme="dark"]')
        self.assertTrue(js.startswith(tk.TW_HEADER))
        self.assertIn("""darkMode: ["class", '[data-theme="dark"]']""", js)
        self.assertIn("Not mapped (no Tailwind key, or the key was taken): "
                      "--__proto__, --colors-ink, --h1, --motion-base, --spacing", js)
        self.assertNotIn("222 47%", js)  # values stay in the CSS
        theme = json.loads(js.split("module.exports = ", 1)[1].rstrip().rstrip(";"))
        self.assertEqual(theme, {
            "colors": {"primary": "hsl(var(--primary) / <alpha-value>)", "ink": "var(--color-ink)",
                       "ring": "rgb(var(--ring) / <alpha-value>)", "overlay": "var(--overlay)"},
            "borderRadius": {"DEFAULT": "var(--radius)", "lg": "var(--radius-lg)"},
            "boxShadow": {"sm": "var(--shadow-sm)"}, "fontFamily": {"sans": "var(--font-sans)"},
            "transitionDuration": {"fast": "var(--duration-fast)"},
            "transitionTimingFunction": {"out": "var(--ease-out)"}})
        self.assertIn('darkMode: "media"', tk.render_tailwind(toks, "media"))
        if shutil.which("node"):  # the file is a module Node can load
            f = self.project / "tailwind.tokens.cjs"
            f.write_text(js)
            out = subprocess.run(["node", "-e", f"process.stdout.write(JSON.stringify(require({json.dumps(str(f))})))"],
                                 capture_output=True, text=True, check=True).stdout
            self.assertEqual(json.loads(out), theme)

    def test_design_md_merge_keeps_everything_outside_the_section(self):
        toks = [{"name": "--a", "value": "a|b", "mode": "light", "role": "other"}]
        new = tk.merge_design_md(None, toks, None)
        self.assertTrue(new.startswith("---\ndesign_profile: TBD\n---\n# Project design system"))
        self.assertIn("| `--a` | other | `a\\|b` | - |", new)
        mine = "---\ndesign_profile: apple-pro\nowner: me\n---\n# Mine\n\nKeep this.\n"
        merged = tk.merge_design_md(mine, toks, None)
        self.assertTrue(merged.startswith(mine))
        again = tk.merge_design_md(merged + "\nAfter.\n", [{**toks[0], "value": "z"}], "apple-data")
        self.assertEqual(again.count(tk.SECTION_START), 1)
        self.assertIn("`z`", again)
        self.assertNotIn("a\\|b", again)
        self.assertIn("Keep this.", again)
        self.assertIn("After.", again)
        self.assertIn("design_profile: apple-data\nowner: me", again)
        with self.assertRaises(tk.ExportError):
            tk.merge_design_md(f"x\n{tk.SECTION_START}\n", toks, None)

    def test_resolve_target_stays_inside_the_project(self):
        self.assertEqual(tk.resolve_target(self.project, "src/tokens.css", ".css"),
                         self.project.resolve() / "src" / "tokens.css")
        os.symlink(tempfile.gettempdir(), self.project / "out")
        (self.project / "link.css").symlink_to(self.project / "src" / "theme.css")
        for rel in ["../x.css", "/etc/x.css", "src/x.md", ".git/x.css", "nope/x.css", "out/x.css", "link.css",
                    "src\\x.css", ""]:
            with self.subTest(rel=rel), self.assertRaises(tk.ExportError):
                tk.resolve_target(self.project, rel, ".css")

    def test_write_refuses_a_file_changed_since_preview(self):
        target = tk.resolve_target(self.project, "tokens.css", ".css")
        sha = tk.write(target, "a\n", None)
        self.assertEqual(target.read_text(), "a\n")
        with self.assertRaises(tk.StaleExport):
            tk.write(target, "b\n", None)
        tk.write(target, "b\n", sha)
        self.assertEqual(target.read_text(), "b\n")
        self.assertEqual([p.name for p in self.project.iterdir() if p.name.startswith(".tokens")], [])

    def test_values_with_semicolons_in_quotes_and_scss_urls(self):
        (self.project / "src" / "x.scss").write_text(
            ':root {\n  --img: url("data:image/svg+xml;utf8,a");\n  --bg: url(http://x/a.png);\n'
            '  --c: red; // a comment\n  --bad: "open;\n}\n')
        t = self.by_key()
        self.assertEqual(t[("--img", "light")]["value"], 'url("data:image/svg+xml;utf8,a")')
        self.assertEqual(t[("--bg", "light")]["value"], "url(http://x/a.png)")
        self.assertEqual(t[("--c", "light")]["value"], "red")
        self.assertNotIn(("--bad", "light"), t)  # never-closed quote: not a token
        self.assertEqual(tk.validate([{"name": "--img", "value": t[("--img", "light")]["value"],
                                       "mode": "light", "role": "other"}])[0]["name"], "--img")

    def test_validate_refuses_comments_escapes_and_unbalanced_values(self):
        ok = {"name": "--a", "value": "1px", "mode": "light", "role": "size"}
        for bad in ["1px /*", "red\\", "calc(1px", "1px)", '"x', "a; b"]:
            with self.subTest(bad=bad), self.assertRaises(tk.ExportError):
                tk.validate([{**ok, "value": bad}])

    def test_design_md_keeps_crlf_and_closes_frontmatter_at_eof(self):
        toks = [{"name": "--a", "value": "red", "mode": "light", "role": "color"}]
        merged = tk.merge_design_md("# T\r\nKeep\r\n", toks, None)
        self.assertNotIn("\n", merged.replace("\r\n", ""))
        self.assertTrue(merged.startswith("# T\r\nKeep\r\n"))
        merged = tk.merge_design_md("---\nfoo: bar\n---", toks, "apple-pro")
        self.assertEqual(merged.count("---\n"), 2)
        self.assertTrue(merged.startswith("---\nfoo: bar\ndesign_profile: apple-pro\n---"))

    def test_write_keeps_file_mode_and_refuses_read_only(self):
        target = self.project / "tokens.css"
        target.write_text("x")
        target.chmod(0o644)
        tk.write(target, "y", tk.sha256(target))
        self.assertEqual(target.stat().st_mode & 0o777, 0o644)
        target.chmod(0o444)
        with self.assertRaises(tk.ExportError):
            tk.resolve_target(self.project, "tokens.css", ".css")
        target.chmod(0o644)
        with self.assertRaises(tk.ExportError):
            tk.resolve_target(self.project, "a\x00.css", ".css")

    def test_read_existing_refuses_non_utf8(self):
        (self.project / "DESIGN.md").write_bytes(b"\xff\xfe bad")
        with self.assertRaises(tk.ExportError):
            tk.read_existing(self.project / "DESIGN.md")


class LabServer(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.project = make_project(Path(self._tmp.name))
        self.lab = server.Lab(self.project, scan_mode="standalone")
        self.srv = server.make_server(self.lab)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self._tmp.cleanup()

    def request(self, method, path, body=None, headers=None, host=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        h = {"Host": host or f"127.0.0.1:{self.port}"}
        if body is not None:
            h.update({"Content-Type": "application/json", "X-Lab-Token": self.lab.token})
        h.update(headers or {})
        conn.request(method, path, json.dumps(body) if body is not None else None, h)
        res = conn.getresponse()
        data = res.read()
        conn.close()
        return res, data

    def test_page_carries_token_and_security_headers(self):
        res, data = self.request("GET", "/")
        self.assertEqual(res.status, 200)
        self.assertIn(self.lab.token.encode(), data)
        self.assertIn("script-src 'self'", res.getheader("Content-Security-Policy"))
        self.assertEqual(res.getheader("X-Content-Type-Options"), "nosniff")

    def test_foreign_host_is_refused(self):
        res, _ = self.request("GET", "/api/tokens", host="evil.example:80")
        self.assertEqual(res.status, 403)

    def test_post_needs_token_and_json(self):
        res, _ = self.request("POST", "/api/scan", {}, headers={"X-Lab-Token": "wrong"})
        self.assertEqual(res.status, 403)
        res, _ = self.request("POST", "/api/scan", {}, headers={"Content-Type": "text/plain"})
        self.assertEqual(res.status, 415)

    def test_static_files_are_a_whitelist(self):
        for path in ["/../scripts/scan.py", "/server.py", "/web/app.js"]:
            res, _ = self.request("GET", path)
            self.assertEqual(res.status, 404, path)
        res, _ = self.request("GET", "/app.js")
        self.assertEqual(res.getheader("Content-Type"), "text/javascript; charset=utf-8")

    def test_history_lists_reviews_marks_corrupt_and_skips_staging(self):
        res, data = self.request("GET", "/api/history")
        reviews = json.loads(data)["reviews"]
        self.assertEqual([r["id"] for r in reviews], ["20261202T100000Z-ux-bb22", "20261201T100000Z-full-aa11"])
        self.assertIn("missing", reviews[0]["corrupt"])
        self.assertEqual(reviews[1]["decision"], "PASS WITH FIXES")
        res, data = self.request("GET", "/api/history/20261201T100000Z-full-aa11")
        self.assertIn("<script>", json.loads(data)["markdown"])  # returned as data, rendered as text
        for rid in [".tmp-review-xyz", "..", "nope"]:
            res, _ = self.request("GET", f"/api/history/{rid}")
            self.assertEqual(res.status, 404, rid)

    def test_scan_runs_the_kit(self):
        res, data = self.request("POST", "/api/scan", {})
        out = json.loads(data)
        self.assertTrue(out["ok"])
        self.assertEqual(out["result"]["mode"], "standalone")
        self.assertIn("DK_RAW_COLOR", {f["rule_id"] for f in out["result"]["findings"]})

    def test_export_preview_then_write_then_stale(self):
        toks = [{"name": "--a", "value": "red", "mode": "light", "role": "color"}]
        body = {"target": "css", "path": "src/tokens.css", "tokens": toks}
        res, data = self.request("POST", "/api/export/preview", body)
        p = json.loads(data)
        self.assertEqual((p["path"], p["exists"], p["base_sha256"]), ("src/tokens.css", False, None))
        self.assertIn("+  --a: red;", p["diff"])
        self.assertFalse((self.project / "src" / "tokens.css").exists())  # preview writes nothing
        res, _ = self.request("POST", "/api/export", {**body, "base_sha256": None})
        self.assertEqual(res.status, 400)  # confirm missing
        res, data = self.request("POST", "/api/export", {**body, "base_sha256": None, "confirm": True})
        self.assertEqual(json.loads(data)["written"], "src/tokens.css")
        res, _ = self.request("POST", "/api/export", {**body, "base_sha256": None, "confirm": True})
        self.assertEqual(res.status, 409)

    def test_export_refuses_bad_profile_and_escape(self):
        toks = [{"name": "--a", "value": "red", "mode": "light", "role": "color"}]
        res, _ = self.request("POST", "/api/export/preview", {"target": "design-md", "profile": "x", "tokens": toks})
        self.assertEqual(res.status, 400)
        res, _ = self.request("POST", "/api/export/preview", {"target": "css", "path": "../x.css", "tokens": toks})
        self.assertEqual(res.status, 400)
        res, data = self.request("POST", "/api/export/preview",
                                 {"target": "design-md", "profile": "apple-pro", "tokens": toks})
        self.assertIn("+design_profile: apple-pro", json.loads(data)["diff"])

    def test_tailwind_export_writes_a_lab_file_only(self):
        toks = [{"name": "--primary", "value": "222 47% 11%", "mode": "light", "role": "color"}]
        body = {"target": "tailwind", "tokens": toks, "dark_style": "media"}
        res, data = self.request("POST", "/api/export/preview", body)
        p = json.loads(data)
        self.assertEqual(p["path"], "tailwind.tokens.cjs")
        self.assertIn('+    "primary": "hsl(var(--primary) / <alpha-value>)"', p["diff"])
        res, data = self.request("POST", "/api/export", {**body, "base_sha256": None, "confirm": True})
        self.assertEqual(json.loads(data)["written"], "tailwind.tokens.cjs")
        (self.project / "tailwind.config.cjs").write_text("module.exports = {}\n")
        for bad in ({"path": "tailwind.config.cjs"}, {"path": "x.js"}, {"dark_style": "body{}"}):
            with self.subTest(bad=bad):
                res, _ = self.request("POST", "/api/export/preview", {**body, **bad})
                self.assertEqual(res.status, 400)

    def test_stories_and_space_endpoints(self):
        from test_lab_components import fake_storybook
        with tempfile.TemporaryDirectory() as sb:
            srv = fake_storybook(Path(sb))
            self.addCleanup(srv.server_close)
            self.addCleanup(srv.shutdown)
            res, data = self.request("POST", "/api/components/stories",
                                     {"base_url": f"http://127.0.0.1:{srv.server_address[1]}"})
            self.assertEqual(res.status, 200, data)
            self.assertEqual(len(json.loads(data)["stories"]), 3)
            for _ in range(2):
                self.lab.fetches.acquire()
            res, _ = self.request("POST", "/api/components/stories", {"base_url": "http://127.0.0.1:1"})
            self.assertEqual(res.status, 429)
            for _ in range(2):
                self.lab.fetches.release()
        res, data = self.request("GET", "/api/components")
        v = json.loads(data)
        self.assertEqual((v["runs"], v["baseline"], v["stories"]), ([], None, []))
        res, _ = self.request("POST", "/api/components/approve", {"run_id": "nope", "confirm": True})
        self.assertEqual(res.status, 400)
        res, _ = self.request("POST", "/api/components/capture", {"base_url": "http://localhost:6006", "stories": ["../x"]})
        self.assertEqual(res.status, 400)
        res, _ = self.request("GET", "/api/other/runs/x")
        self.assertEqual(res.status, 404)

    def test_elements_endpoints(self):
        from test_lab_visual import fake_node
        res, data = self.request("GET", "/api/elements")
        v = json.loads(data)
        self.assertEqual((res.status, v["runs"], v["baseline"], v["job"]), (200, [], None, None))
        res, _ = self.request("POST", "/api/elements/capture", {"base_url": "http://localhost:3000", "elements": [{"route": "/"}],
                                                               "viewports": [390], "themes": ["light"]})
        self.assertEqual(res.status, 400)
        (self.project / "node_modules" / "playwright").mkdir(parents=True)
        (self.project / "node_modules" / "playwright" / "package.json").write_text("{}")
        self.lab.node = fake_node(Path(self._tmp.name))
        items = [{"route": "/", "selector": "header nav"}]
        res, data = self.request("POST", "/api/elements/capture", {"base_url": "http://localhost:3000", "elements": items,
                                                                  "viewports": [390], "themes": ["light"]})
        run = json.loads(data)
        self.assertEqual((res.status, run["status"]), (200, "ok"))
        res, data = self.request("GET", "/api/elements")
        self.assertEqual(json.loads(data)["job"]["elements"], items)
        res, data = self.request("GET", f"/api/elements/runs/{run['id']}")
        self.assertEqual(res.status, 200)
        res, data = self.request("POST", "/api/elements/approve", {"run_id": run["id"], "confirm": True})
        self.assertEqual(json.loads(data)["run_id"], run["id"])
        self.assertIsNone(json.loads(self.request("GET", "/api/visual")[1])["baseline"])  # pages keep theirs

    def test_odd_review_json_shows_as_corrupt(self):
        bad = self.project / ".akos" / "reviews" / "20261203T100000Z-ux-cc33"
        bad.mkdir()
        (bad / "report.md").write_text("x")
        (bad / "metadata.json").write_text("[]")
        (bad / "report.json").write_text('{"decision": "PASS", "scores": {"ux": NaN}}')
        res, data = self.request("GET", "/api/history")
        self.assertEqual(res.status, 200)
        self.assertIn("corrupt", json.loads(data)["reviews"][0])

    def test_export_refuses_hand_written_css_and_non_utf8(self):
        toks = [{"name": "--a", "value": "red", "mode": "light", "role": "color"}]
        res, data = self.request("POST", "/api/export/preview", {"target": "css", "path": "src/theme.css", "tokens": toks})
        self.assertEqual(res.status, 400)
        self.assertIn("not written by the Lab", json.loads(data)["error"])
        (self.project / "DESIGN.md").write_bytes(b"\xff\xfe")
        res, _ = self.request("POST", "/api/export/preview", {"target": "design-md", "tokens": toks})
        self.assertEqual(res.status, 400)
        res, _ = self.request("POST", "/api/export/preview", {"target": "css", "path": "a\u0000.css", "tokens": toks})
        self.assertEqual(res.status, 400)

    def test_visual_without_playwright_is_pending_and_capture_refused(self):
        self.lab.playwright_dir = str(self.project)  # no node_modules/playwright there
        res, data = self.request("GET", "/api/visual")
        v = json.loads(data)
        self.assertFalse(v["available"])
        self.assertIn("Visual verification pending", v["hint"])
        job = {"base_url": "http://localhost:3000", "routes": ["/"], "viewports": [390], "themes": ["light"]}
        res, data = self.request("POST", "/api/visual/capture", job)
        self.assertEqual(res.status, 400)
        self.assertFalse((self.project / ".ipaud").exists())  # nothing written when it cannot run

    def test_visual_capture_through_the_api(self):
        from test_lab_visual import fake_node
        (self.project / "node_modules" / "playwright").mkdir(parents=True)
        (self.project / "node_modules" / "playwright" / "package.json").write_text("{}")
        self.lab.node = fake_node(Path(self._tmp.name))
        job = {"base_url": "http://127.0.0.1:5173", "routes": ["/"], "viewports": [390], "themes": ["light"]}
        res, data = self.request("POST", "/api/visual/capture", job)
        run = json.loads(data)
        self.assertEqual((res.status, run["status"]), (200, "ok"))
        res, data = self.request("GET", f"/api/visual/image/{run['id']}/shots/root__390__light.png")
        self.assertEqual((res.status, res.getheader("Content-Type")), (200, "image/png"))
        for path in [f"/api/visual/image/{run['id']}/shots/..%2Frun.json", f"/api/visual/image/{run['id']}/run.json/x",
                     "/api/visual/runs/../../etc"]:
            res, _ = self.request("GET", path)
            self.assertEqual(res.status, 404, path)
        res, _ = self.request("POST", "/api/visual/approve", {"run_id": run["id"]})
        self.assertEqual(res.status, 400)  # confirm missing
        res, data = self.request("POST", "/api/visual/approve", {"run_id": run["id"], "confirm": True})
        self.assertEqual(json.loads(data)["run_id"], run["id"])
        res, data = self.request("GET", "/api/visual")
        self.assertEqual(json.loads(data)["baseline"]["run_id"], run["id"])

    def test_motion_and_compare_through_the_api(self):
        from test_lab_motion import EDITS, fake_node
        (self.project / "src" / "anim.css").write_text(".s { animation: r 1s infinite; }\n")
        res, data = self.request("GET", "/api/motion")
        m = json.loads(data)
        self.assertEqual((res.status, m["summary"]["loops"], m["rendered"]), (200, 1, None))
        job = {"base_url": "http://127.0.0.1:5173", "routes": ["/"], "viewport": 390, "theme": "light", "tokens": EDITS}
        res, _ = self.request("POST", "/api/compare", job, headers={"X-Lab-Token": "wrong"})
        self.assertEqual(res.status, 403)
        self.lab.playwright_dir = str(self.project)  # no node_modules/playwright there yet
        res, data = self.request("POST", "/api/compare", job)
        self.assertEqual(res.status, 400)
        self.assertIn("Visual verification pending", json.loads(data)["error"])
        self.lab.playwright_dir = None
        (self.project / "node_modules" / "playwright").mkdir(parents=True)
        (self.project / "node_modules" / "playwright" / "package.json").write_text("{}")
        self.lab.node = fake_node(Path(self._tmp.name))
        res, data = self.request("POST", "/api/compare", job)
        c = json.loads(data)
        self.assertEqual((res.status, c["status"]), (200, "ok"))
        res, _ = self.request("GET", f"/api/compare/image/{c['id']}/b/root__390__light.png")
        self.assertEqual((res.status, res.getheader("Content-Type")), (200, "image/png"))
        for path in [f"/api/compare/image/{c['id']}/b/..%2Fcompare.json",
                     f"/api/compare/image/{c['id']}/shots/root__390__light.png"]:
            res, _ = self.request("GET", path)
            self.assertEqual(res.status, 404, path)
        res, data = self.request("GET", "/api/compare")
        self.assertEqual(json.loads(data)["latest"]["id"], c["id"])
        res, data = self.request("POST", "/api/motion/render", {"base_url": "http://127.0.0.1:5173", "routes": ["/"]})
        self.assertEqual(json.loads(data)["routes"][0]["elements"][0]["effect"], "stops")
        res, data = self.request("POST", "/api/compare", {**job, "tokens": [{**EDITS[0], "value": "red;}x{"}]})
        self.assertEqual(res.status, 400)


    def test_evidence_through_the_api(self):
        scan = {"mode": "standalone", "status": "ok", "findings": [
            {"rule_id": "DK_TINY_TEXT", "severity": "LOW", "evidence": [{"path": "src/theme.css", "line_start": 1}]}]}
        res, _ = self.request("POST", "/api/evidence", {"scan": scan}, headers={"X-Lab-Token": "wrong"})
        self.assertEqual(res.status, 403)
        for body in [{"scan": "nope"}, {"scan": scan, "run_id": 5}, {"scan": scan, "run_id": "20990101T000000000Z-00000000"}]:
            res, _ = self.request("POST", "/api/evidence", body)
            self.assertEqual(res.status, 400, body)
        res, data = self.request("POST", "/api/evidence", {"scan": scan})
        ev = json.loads(data)
        self.assertEqual((res.status, ev["findings"][0]["status"]), (200, "untested"))
        self.assertTrue((self.project / ".ipaud" / "lab" / "evidence.json").is_file())


class LabUi(unittest.TestCase):
    def test_lab_ui_passes_the_kits_own_rules(self):
        sys.path.insert(0, str(KIT / "scripts"))
        import standalone
        result = standalone.scan(KIT / "lab")
        self.assertEqual((result["status"], result["findings"]), ("ok", []))

    def test_ui_never_writes_html_from_data(self):
        js = (KIT / "lab" / "web" / "app.js").read_text()
        for sink in ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"]:
            self.assertFalse(sink in js, sink)


if __name__ == "__main__":
    unittest.main()
