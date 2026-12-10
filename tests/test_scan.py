import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from scan import scan, markdown
class ScanTests(unittest.TestCase):
    def test_signals_and_exclusions(self):
        with tempfile.TemporaryDirectory() as d:
            r=Path(d); (r/'App.tsx').write_text('<div className="rounded-3xl shadow-2xl focus:outline-none text-[9px] bg-[#ffffff]"/>')
            (r/'node_modules').mkdir(); (r/'node_modules/x.css').write_text('outline:none;')
            (r/'link.css').symlink_to(r/'App.tsx')
            out=scan(r); self.assertEqual(out['files_scanned'],1); self.assertEqual(len(out['findings']),5); self.assertEqual(out['skipped']['symlink'],1); self.assertIn('focus-removal',markdown(out)); self.assertNotIn('focus-removal',scan(r,disabled=['focus-removal'])['counts']); self.assertEqual(scan(r,excludes=['*.tsx'])['files_scanned'],0)
    def test_clean_and_size(self):
        with tempfile.TemporaryDirectory() as d:
            r=Path(d); (r/'style.css').write_text('a { color: var(--text); }'); self.assertEqual(scan(r)['findings'],[]); self.assertEqual(scan(r,max_bytes=1)['skipped']['oversize'],1)
if __name__=='__main__': unittest.main()
