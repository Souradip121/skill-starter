import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import new_skill  # noqa: E402
import skill_lint  # noqa: E402


class TestNewSkill(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_creates_a_named_copy_of_the_template(self):
        dest = new_skill.make_skill("summarizing-meetings", self.tmp)
        self.assertEqual(dest, self.tmp / "summarizing-meetings")
        text = (dest / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("name: summarizing-meetings", text)
        self.assertIn("# Summarizing meetings", text)
        self.assertNotIn("TODO-skill-name", text)
        for rel in ("references/REFERENCE.md", "scripts/check_output.py", "evals/trigger_queries.json"):
            self.assertTrue((dest / rel).is_file(), rel)

    def test_new_skill_only_fails_on_the_parts_you_must_write(self):
        dest = new_skill.make_skill("summarizing-meetings", self.tmp)
        found = {f.code for f in skill_lint.lint_skill(dest)}
        self.assertEqual(found, {"placeholder", "placeholder-body"})

    def test_refuses_to_overwrite(self):
        new_skill.make_skill("summarizing-meetings", self.tmp)
        with self.assertRaises(FileExistsError):
            new_skill.make_skill("summarizing-meetings", self.tmp)

    def test_rejects_bad_names(self):
        for bad in ("Summarize", "my_skill", "-lead", "trail-", "double--hyphen", "synced", "a" * 65):
            with self.assertRaises(ValueError, msg=bad):
                new_skill.make_skill(bad, self.tmp)

    def test_cli(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = new_skill.main(["writing-notes", "--into", str(self.tmp)])
        self.assertEqual(code, 0)
        self.assertIn("skill_lint.py", out.getvalue())
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(new_skill.main(["writing-notes", "--into", str(self.tmp)]), 1)


class TestTemplateScript(unittest.TestCase):
    def test_check_output(self):
        sys.path.insert(0, str(ROOT / "template" / "scripts"))
        import check_output
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "good.md"
            good.write_text("Done.\n", encoding="utf-8")
            todo = Path(tmp) / "todo.md"
            todo.write_text("Intro\nTODO finish\n", encoding="utf-8")
            self.assertEqual(check_output.problems(good), [])
            self.assertEqual(len(check_output.problems(todo)), 1)
            self.assertIn("missing", check_output.problems(Path(tmp) / "nope.md")[0])


if __name__ == "__main__":
    unittest.main()
