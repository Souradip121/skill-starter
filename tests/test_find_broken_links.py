import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "examples" / "fixing-markdown-links" / "scripts"))

import find_broken_links as fbl  # noqa: E402


class TestFindBrokenLinks(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "project"
        (self.root / "docs" / "images").mkdir(parents=True)
        (self.root / "docs" / "images" / "Hero.png").write_bytes(b"png")
        (self.root / "docs" / "setup.md").write_text("# Setup\n", encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def check(self, text: str):
        md = self.root / "README.md"
        md.write_text(text, encoding="utf-8")
        return fbl.check_file(md, self.root)

    def test_good_links_pass(self):
        self.assertEqual(self.check("[setup](docs/setup.md#install) ![hero](docs/images/Hero.png)\n"), [])

    def test_missing_file(self):
        problems = self.check("Read [the guide](docs/guide.md).\n")
        self.assertEqual(problems, [("README.md", 1, "docs/guide.md", "missing")])

    def test_case_mismatch(self):
        problems = self.check("![hero](docs/images/hero.png)\n")
        self.assertEqual(len(problems), 1)
        # Case-insensitive disks (Windows, macOS) say "case mismatch"; Linux says "missing". Both get flagged.
        self.assertTrue(problems[0][3] == "missing" or problems[0][3].startswith("case mismatch"))

    def test_skips_urls_anchors_and_code(self):
        text = ("[web](https://example.com/x.md) [mail](mailto:a@b.c) [top](#intro)\n"
                "`[not a link](nope.md)`\n```\n[also not](nope.md)\n```\n")
        self.assertEqual(self.check(text), [])

    def test_reference_style_definitions(self):
        problems = self.check("See [guide][g].\n\n[g]: docs/missing.md\n")
        self.assertEqual([p[2] for p in problems], ["docs/missing.md"])

    def test_outside_project(self):
        problems = self.check("[up](../elsewhere.md)\n")
        self.assertEqual(problems[0][3], "points outside the project")

    def test_main_exit_codes(self):
        (self.root / "README.md").write_text("[ok](docs/setup.md)\n", encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(fbl.main([str(self.root)]), 0)
            (self.root / "BROKEN.md").write_text("[bad](nope.md)\n", encoding="utf-8")
            self.assertEqual(fbl.main([str(self.root)]), 1)
        self.assertIn("BROKEN.md:1  nope.md  missing", out.getvalue())


if __name__ == "__main__":
    unittest.main()
