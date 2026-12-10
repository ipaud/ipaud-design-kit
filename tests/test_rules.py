"""Detector behaviour: every benchmark case, run through the standalone runner,
plus edge cases that are easier to state inline."""
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import KIT  # noqa: E402
import standalone  # noqa: E402

CASES = KIT / "benchmarks" / "cases"
EXPECTED_HIT = re.compile(r"path: fixture/(\S+)\n\s+line: (\d+)")


def scan_files(files: dict, only: str | None = None) -> list:
    """Scan a throwaway project; return sorted (rule, file, line, severity, confidence),
    optionally for one rule only."""
    with tempfile.TemporaryDirectory() as d:
        root = Path(d).resolve()
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text, encoding="utf-8")
        result = standalone.scan(root)
        assert result["errors"] == [], result["errors"]
        return sorted((f["rule_id"], Path(f["evidence"][0]["path"]).relative_to(root).as_posix(),
                       f["evidence"][0]["line_start"], f["severity"], f["confidence"])
                      for f in result["findings"] if only in (None, f["rule_id"]))


class BenchmarkCorpusCase(unittest.TestCase):
    def test_every_case_yields_exactly_its_expected_findings(self):
        cases = sorted(p for p in CASES.iterdir() if p.is_dir())
        self.assertGreaterEqual(len(cases), 15)
        for case in cases:
            with self.subTest(case=case.name):
                expected_text = (case / "expected.yaml").read_text()
                rule = re.search(r"rules_under_test: \[(\w+)\]", expected_text).group(1)
                fixture = (case / "fixture").resolve()
                result = standalone.scan(fixture)
                self.assertEqual(result["errors"], [])
                got = sorted((Path(f["evidence"][0]["path"]).relative_to(fixture).as_posix(),
                              f["evidence"][0]["line_start"])
                             for f in result["findings"] if f["rule_id"] == rule)
                want = sorted((p, int(n)) for p, n in EXPECTED_HIT.findall(expected_text))
                self.assertEqual(got, want)


class DetectorEdgeCase(unittest.TestCase):
    def test_base_outline_removal_is_cleared_by_a_global_focus_visible_rule(self):
        hits = scan_files({"a.css": "button { outline: none; }\n",
                           "b.css": ":focus-visible { outline: 2px solid var(--ring); }\n"})
        self.assertEqual([h for h in hits if h[0] == "DK_FOCUS_OUTLINE_REMOVED"], [])

    def test_tailwind_removal_with_global_focus_rule_drops_to_low_confidence(self):
        hits = scan_files({"A.tsx": '<a className="outline-none" />\n',
                           "b.css": ":focus-visible { outline: 2px solid blue; }\n"})
        self.assertEqual([h[4] for h in hits if h[0] == "DK_FOCUS_OUTLINE_REMOVED"], ["Low"])

    def test_focus_block_with_only_outline_zero_is_flagged(self):
        hits = scan_files({"a.css": ".btn:focus {\n  outline: 0;\n}\n"})
        self.assertEqual([h[:3] for h in hits], [("DK_FOCUS_OUTLINE_REMOVED", "a.css", 2)])

    def test_tiny_text_severity_splits_at_10px(self):
        hits = scan_files({"a.css": ".a { font-size: 10px; }\n.b { font-size: 11px; }\n"})
        self.assertEqual([(h[2], h[3]) for h in hits], [(1, "MEDIUM"), (2, "LOW")])

    def test_spinner_is_low_other_loops_medium(self):
        hits = scan_files({"A.tsx": '<i className="animate-spin" />\n<i className="animate-bounce" />\n'})
        self.assertEqual([(h[2], h[3]) for h in hits], [(1, "LOW"), (2, "MEDIUM")])

    def test_reduced_motion_hook_in_a_ts_file_counts_as_a_guard(self):
        hits = scan_files({"a.css": ".x { animation: spin 1s linear infinite; }\n",
                           "useMotion.ts": "export const m = useReducedMotion()\n"})
        self.assertEqual(hits, [])

    def test_aesthetic_choices_alone_are_never_findings(self):
        hits = scan_files({
            "a.css": ".hero { background: linear-gradient(90deg, var(--ink), var(--ink-2)); border-radius: 32px; "
                     "box-shadow: 0 30px 60px rgb(0 0 0 / .4); opacity: .8; }\n",
            "A.tsx": '<div className="bg-gradient-to-r rounded-3xl shadow-2xl bg-black/50" />\n'})
        self.assertEqual(hits, [])

    def test_descendant_variant_outline_removal_is_skipped(self):
        self.assertEqual(scan_files({"A.tsx": '<div className="[&_.recharts-layer]:outline-none" />\n'}), [])

    def test_roving_focus_highlight_counts_as_a_replacement(self):
        self.assertEqual(scan_files({"C.tsx": 'const i = "px-2 outline-none data-[selected=true]:bg-accent"\n'}), [])

    def test_overlay_container_outline_removal_is_low_confidence(self):
        hits = scan_files({"D.tsx": 'const c = "z-50 outline-none data-[state=open]:animate-in"\n'})
        self.assertEqual([h[4] for h in hits], ["Low"])

    def test_near_opaque_glass_is_its_own_fallback(self):
        self.assertEqual(scan_files({"N.tsx": '<nav className="bg-card/95 backdrop-blur" />\n',
                                     "a.css": ".n { background: rgba(255,255,255,.9); backdrop-filter: blur(8px); }\n",
                                     "b.css": ".m { background: #fff; backdrop-filter: blur(8px); }\n"},
                                    only="DK_GLASS_NO_FALLBACK"), [])

    def test_translucent_glass_is_still_flagged(self):
        hits = scan_files({"a.css": ".n { background: rgb(255 255 255 / 0.6); backdrop-filter: blur(8px); }\n",
                           "N.tsx": '<nav className="bg-white/[.5] backdrop-blur" />\n'},
                          only="DK_GLASS_NO_FALLBACK")
        self.assertEqual([h[:2] for h in hits], [("DK_GLASS_NO_FALLBACK", "N.tsx"), ("DK_GLASS_NO_FALLBACK", "a.css")])

    def test_skeleton_pulse_is_low(self):
        hits = scan_files({"S.tsx": '<div className="animate-pulse rounded-md" />\n'})
        self.assertEqual([h[3] for h in hits], ["LOW"])

    def test_glob_string_does_not_open_a_comment(self):
        hits = scan_files({"Globs.tsx": 'const g = "./src/**/*.{ts,tsx}"\nconst c = "transition-all"\n// x */\n',
                           "A.tsx": 'const u = "//cdn.x/a.css"; const c = "transition-all"\n'})
        self.assertEqual([h[:3] for h in hits], [("DK_TRANSITION_ALL", "A.tsx", 1),
                                                 ("DK_TRANSITION_ALL", "Globs.tsx", 2)])

    def test_scss_line_comment_is_masked(self):
        self.assertEqual(scan_files({"a.scss": "// font-size: 8px;\n.a { color: red; }\n"}), [])

    def test_border_radius_is_not_a_focus_replacement(self):
        hits = scan_files({"a.css": "button:focus { outline: none; border-radius: 4px; background: transparent; }\n"})
        self.assertEqual([h[0] for h in hits], ["DK_FOCUS_OUTLINE_REMOVED"])

    def test_box_shadow_none_is_not_a_global_focus_rule(self):
        hits = scan_files({"a.css": "button { outline: none; }\n:focus-visible { box-shadow: none; }\n"})
        self.assertEqual([h[0] for h in hits], ["DK_FOCUS_OUTLINE_REMOVED"])

    def test_token_or_transparent_background_is_not_opaque(self):
        hits = scan_files({"a.css": ".g { background: var(--glass-bg); backdrop-filter: blur(12px); }\n"
                                    ".h { background: rgba(0,0,0,0); backdrop-filter: blur(4px); }\n"},
                          only="DK_GLASS_NO_FALLBACK")
        self.assertEqual([h[2] for h in hits], [1, 2])

    def test_variants_with_brackets_are_tokens(self):
        hits = scan_files({"A.tsx": '<i className="data-[state=open]:animate-bounce [&>svg]:backdrop-blur-md" />\n'})
        self.assertEqual(sorted(h[0] for h in hits), ["DK_GLASS_NO_FALLBACK", "DK_MOTION_NO_REDUCED_MOTION"])

    def test_transition_all_in_a_list_or_js_string(self):
        hits = scan_files({"a.css": ".a { transition: opacity .2s, all .3s; }\n",
                           "S.tsx": "const s = { transition: 'all .3s' }\n"})
        self.assertEqual(len(hits), 2)

    def test_urls_are_not_treated_as_comments(self):
        hits = scan_files({"A.tsx": 'const u = "https://x.dev"; const c = "transition-all"\n'})
        self.assertEqual([h[:3] for h in hits], [("DK_TRANSITION_ALL", "A.tsx", 1)])



class PhaseTwoEdgeCase(unittest.TestCase):
    def test_radius_below_threshold_and_equivalent_units(self):
        css = ".a{border-radius:8px}.b{border-radius:.5rem}.c{border-radius:8px 8px 0 0}.d{border-radius:12px}.e{border-radius:20px}\n"
        self.assertEqual(scan_files({"a.css": css}, only="DK_RADIUS_SCALE_DRIFT"), [])

    def test_radius_drift_counts_tailwind_arbitrary_values(self):
        hits = scan_files({"a.css": ".a{border-radius:3px}.b{border-radius:5px}.c{border-radius:7px}\n",
                           "A.tsx": '<i className="rounded-[11px]" />\n'}, only="DK_RADIUS_SCALE_DRIFT")
        self.assertEqual([h[1] for h in hits], ["A.tsx", "a.css"])

    def test_tailwind_and_css_shadow_with_same_value_count_once(self):
        hits = scan_files({"a.css": ".a{box-shadow:0 1px 2px red}.b{box-shadow:0 2px 4px red}.c{box-shadow:0 3px 6px red}\n",
                           "A.tsx": '<i className="shadow-[0_1px_2px_red]" />\n'}, only="DK_SHADOW_SCALE_DRIFT")
        self.assertEqual(hits, [])

    def test_raw_color_in_js_style_but_not_in_definitions_or_shadows(self):
        hits = scan_files({"A.tsx": "const s = { color: '#fff' }\n",
                           "a.css": ":root { --x: #fff; }\n.a { box-shadow: 0 0 0 2px #0af; }\n"}, only="DK_RAW_COLOR")
        self.assertEqual([h[1] for h in hits], ["A.tsx"])

    def test_fixed_width_respects_queries_and_variants(self):
        hits = scan_files({
            "a.css": "@container (min-width: 500px) { .c { width: 500px; } }\n"
                     "@media (width >= 768px) { .d { width: 600px; } }\n",
            "A.tsx": '<i className="sm:w-[480px]" />\n<i className="!w-[500px]" />\n'}, only="DK_FIXED_WIDTH_OVERFLOW")
        self.assertEqual([h[1:3] for h in hits], [("A.tsx", 2)])

    def test_generic_copy_severity_and_placeholder_props(self):
        hits = scan_files({"P.tsx": '<input placeholder={"Jane Doe"} />\n<p>Your Company</p>\n<p>Elevate your team</p>\n'},
                          only="DK_GENERIC_COPY")
        self.assertEqual([(h[2], h[3], h[4]) for h in hits], [(2, "MEDIUM", "High"), (3, "LOW", "Low")])

    def test_important_in_forced_colors_is_legit_spaced_form_is_not(self):
        hits = scan_files({"a.css": "@media (forced-colors: active) { a { color: LinkText !important; } }\n"
                                    ".x { margin: 0 ! important; }\n"}, only="DK_IMPORTANT")
        self.assertEqual([h[2] for h in hits], [2])

    def test_raw_color_is_one_finding_per_file_listing_lines(self):
        result_lines = scan_files({"a.css": ".a{color:#111}\n.b{background:#222}\n.c{border-color:#333}\n"},
                                  only="DK_RAW_COLOR")
        self.assertEqual([h[2] for h in result_lines], [1])
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "a.css").write_text(".a{color:#111}\n.b{background:#222}\n")
            detail = standalone.scan(Path(d).resolve())["findings"][0]["recommendation"]
        self.assertIn("2 lines with literal colours in this file (lines 1, 2)", detail)

    def test_absolute_decoration_is_low_confidence(self):
        hits = scan_files({"A.tsx": '<i className="absolute h-[520px] w-[520px]" />\n'}, only="DK_FIXED_WIDTH_OVERFLOW")
        self.assertEqual([h[4] for h in hits], ["Low"])

    def test_minified_files_are_skipped_by_every_rule(self):
        self.assertEqual(scan_files({"app.css": ".a{transition:all 1s;color:#111;font-size:8px}" * 100}), [])

    def test_gradient_text_css_global_supports_guard(self):
        css = ".t { background: linear-gradient(red, blue); background-clip: text; color: transparent; }\n"
        self.assertEqual(len(scan_files({"a.css": css}, only="DK_GRADIENT_TEXT")), 1)
        guarded = css + "@supports not (background-clip: text) { .t { color: navy; } }\n"
        self.assertEqual(scan_files({"a.css": guarded}, only="DK_GRADIENT_TEXT"), [])

if __name__ == "__main__":
    unittest.main()
