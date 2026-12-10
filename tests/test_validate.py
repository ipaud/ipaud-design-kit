"""validate.py must refuse a design profile that marks a safety-floor rule as intended."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]


class ValidateCase(unittest.TestCase):
    def run_validate(self, root: Path) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(root / "scripts" / "validate.py")],
                              capture_output=True, text=True, check=False)

    def test_kit_validates(self):
        self.assertEqual(self.run_validate(KIT).returncode, 0)

    def test_floor_rule_in_intended_signals_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "kit"
            shutil.copytree(KIT, root, ignore=shutil.ignore_patterns(".git", "__pycache__"))
            profile = root / "profiles" / "editorial.md"
            profile.write_text(profile.read_text().replace(
                "intended_signals: []", 'intended_signals: ["DK_FOCUS_OUTLINE_REMOVED"]'))
            proc = self.run_validate(root)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("floor rules", proc.stderr)


if __name__ == "__main__":
    unittest.main()
