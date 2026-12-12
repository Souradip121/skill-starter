import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import skill_lint  # noqa: E402

GOOD_DESC = (
    "Turns a folder of meeting notes into a one-page weekly summary. Use when the user asks for a "
    "weekly recap, a status update or what happened this week, even if they don't say summary."
)


def make_skill(root: Path, folder: str = "summarizing-meetings", frontmatter: str | None = None,
               body: str = "# Summarizing meetings\n\nRead the notes, then write the summary.\n",
               files: dict | None = None) -> Path:
    skill = root / folder
    skill.mkdir(parents=True, exist_ok=True)
    if frontmatter is None:
        frontmatter = f"name: {folder}\ndescription: {GOOD_DESC}\n"
    (skill / "SKILL.md").write_text(f"---\n{frontmatter}---\n\n{body}", encoding="utf-8")
    for rel, text in (files or {}).items():
        path = skill / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return skill


def codes(findings):
    return {f.code for f in findings}


class LintTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def lint(self, **kwargs):
        return skill_lint.lint_skill(make_skill(self.tmp, **kwargs))


class TestShippedFolders(unittest.TestCase):
    def test_example_skill_is_clean(self):
        findings = skill_lint.lint_skill(ROOT / "examples" / "fixing-markdown-links")
        self.assertEqual(findings, [])

    def test_template_flags_its_placeholders(self):
        found = codes(skill_lint.lint_skill(ROOT / "template"))
        self.assertIn("placeholder", found)
        self.assertNotIn("reference-missing", found)
        self.assertNotIn("secret", found)


class TestFrontmatter(LintTestCase):
    def test_good_skill_has_no_findings(self):
        self.assertEqual(self.lint(), [])

    def test_missing_frontmatter(self):
        skill = self.tmp / "no-front"
        skill.mkdir()
        (skill / "SKILL.md").write_text("# Just a title\n\nSome text.\n", encoding="utf-8")
        self.assertIn("no-frontmatter", codes(skill_lint.lint_skill(skill)))

    def test_unclosed_frontmatter(self):
        skill = self.tmp / "open-front"
        skill.mkdir()
        (skill / "SKILL.md").write_text("---\nname: open-front\ndescription: x\n", encoding="utf-8")
        self.assertIn("frontmatter-unclosed", codes(skill_lint.lint_skill(skill)))

    def test_missing_skill_md(self):
        (self.tmp / "empty").mkdir()
        self.assertIn("no-skill-md", codes(skill_lint.lint_skill(self.tmp / "empty")))

    def test_lowercase_skill_md(self):
        skill = self.tmp / "lower-case"
        skill.mkdir()
        (skill / "skill.md").write_text(f"---\nname: lower-case\ndescription: {GOOD_DESC}\n---\n\nBody\n",
                                        encoding="utf-8")
        self.assertIn("skill-md-case", codes(skill_lint.lint_skill(skill)))

    def test_byte_order_mark_is_reported_but_parsed(self):
        skill = self.tmp / "with-bom"
        skill.mkdir()
        (skill / "SKILL.md").write_text(f"﻿---\nname: with-bom\ndescription: {GOOD_DESC}\n---\n\nBody\n",
                                        encoding="utf-8")
        self.assertEqual(codes(skill_lint.lint_skill(skill)), {"bom"})

    def test_tab_indentation(self):
        found = self.lint(frontmatter=f"name: summarizing-meetings\ndescription: {GOOD_DESC}\nmetadata:\n\tauthor: me\n")
        self.assertIn("yaml-tab", codes(found))

    def test_unquoted_colon_is_a_warning(self):
        fm = "name: summarizing-meetings\ndescription: Two modes: quick and deep. Use when the user wants a weekly recap of meetings.\n"
        self.assertIn("yaml-colon", codes(self.lint(frontmatter=fm)))

    def test_quoted_colon_is_fine(self):
        fm = ('name: summarizing-meetings\ndescription: "Two modes: quick and deep. Use when the user '
              'wants a weekly recap of their meetings."\n')
        self.assertEqual(self.lint(frontmatter=fm), [])

    def test_hash_comment_drops_text(self):
        fm = "name: summarizing-meetings\ndescription: Summarizes notes for issue #12 and more. Use when the user wants a weekly recap.\n"
        self.assertIn("yaml-comment", codes(self.lint(frontmatter=fm)))

    def test_folded_description_is_joined(self):
        fm = ("name: summarizing-meetings\ndescription: >\n  Turns meeting notes into a weekly summary.\n"
              "  Use when the user asks for a weekly recap or a status update.\n")
        lines = fm.splitlines()
        data, _, findings = skill_lint.parse_frontmatter(lines, 2)
        self.assertEqual(findings, [])
        self.assertEqual(data["description"], "Turns meeting notes into a weekly summary. "
                                              "Use when the user asks for a weekly recap or a status update.")

    def test_lists_and_maps_parse(self):
        lines = ["allowed-tools:", "  - Read", "  - Grep", "metadata:", "  author: me", "  version: \"1.0\""]
        data, _, findings = skill_lint.parse_frontmatter(lines, 2)
        self.assertEqual(findings, [])
        self.assertEqual(data["allowed-tools"], ["Read", "Grep"])
        self.assertEqual(data["metadata"], {"author": "me", "version": "1.0"})

    def test_unknown_field_suggests_the_real_one(self):
        found = self.lint(frontmatter=f"name: summarizing-meetings\ndescription: {GOOD_DESC}\nallowed_tools: Read\n")
        msgs = [f.message for f in found if f.code == "unknown-field"]
        self.assertTrue(msgs and "allowed-tools" in msgs[0])

    def test_never_invoked(self):
        fm = (f"name: summarizing-meetings\ndescription: {GOOD_DESC}\n"
              "disable-model-invocation: true\nuser-invocable: no\n")
        self.assertIn("never-invoked", codes(self.lint(frontmatter=fm)))

    def test_bad_boolean(self):
        fm = f"name: summarizing-meetings\ndescription: {GOOD_DESC}\nuser-invocable: sometimes\n"
        self.assertIn("not-boolean", codes(self.lint(frontmatter=fm)))


class TestName(LintTestCase):
    def test_missing_name_is_a_warning(self):
        found = self.lint(frontmatter=f"description: {GOOD_DESC}\n")
        self.assertEqual(codes(found), {"name-missing"})

    def test_format_and_mismatch(self):
        found = codes(self.lint(frontmatter=f"name: Summarizing_Meetings\ndescription: {GOOD_DESC}\n"))
        self.assertTrue({"name-format", "name-folder-mismatch"} <= found)

    def test_refused_characters(self):
        found = codes(self.lint(frontmatter=f"name: summarizing<meetings>\ndescription: {GOOD_DESC}\n"))
        self.assertIn("name-refused", found)

    def test_reserved_word(self):
        found = self.lint(folder="claude-helper", frontmatter=f"name: claude-helper\ndescription: {GOOD_DESC}\n")
        self.assertEqual(codes(found), {"name-reserved"})

    def test_too_long(self):
        name = "a" * 65
        found = codes(self.lint(folder=name, frontmatter=f"name: {name}\ndescription: {GOOD_DESC}\n"))
        self.assertIn("name-too-long", found)


class TestDescription(LintTestCase):
    def fm(self, desc, extra=""):
        return f"name: summarizing-meetings\ndescription: {desc}\n{extra}"

    def test_missing(self):
        self.assertIn("description-missing", codes(self.lint(frontmatter="name: summarizing-meetings\n")))

    def test_too_long_for_spec_is_a_warning(self):
        desc = GOOD_DESC + " More words here." * 60
        found = self.lint(frontmatter=self.fm(desc))
        self.assertIn("description-long", codes(found))
        self.assertTrue(all(f.level == "warn" for f in found))

    def test_truncated_in_listing_is_an_error(self):
        desc = GOOD_DESC + " More words here." * 60
        when = "Trigger phrases go here. " * 30
        found = codes(self.lint(frontmatter=self.fm(desc, f"when_to_use: {when}\n")))
        self.assertIn("description-truncated", found)

    def test_no_trigger_clause(self):
        desc = "Turns a folder of meeting notes into a one-page weekly summary with decisions and owners."
        self.assertEqual(codes(self.lint(frontmatter=self.fm(desc))), {"description-no-trigger"})

    def test_when_to_use_counts_as_trigger(self):
        desc = "Turns a folder of meeting notes into a one-page weekly summary with decisions and owners."
        found = self.lint(frontmatter=self.fm(desc, "when_to_use: weekly recap, status update, what happened\n"))
        self.assertEqual(found, [])

    def test_vague(self):
        self.assertIn("description-vague", codes(self.lint(frontmatter=self.fm("Helps with notes."))))

    def test_first_person(self):
        desc = "I can help you summarize meeting notes. Use when the user wants a weekly recap of meetings."
        self.assertIn("description-person", codes(self.lint(frontmatter=self.fm(desc))))

    def test_xml_tag(self):
        desc = "Summarizes notes into <summary> blocks. Use when the user wants a weekly recap of meetings."
        self.assertIn("description-xml", codes(self.lint(frontmatter=self.fm(desc))))


class TestBodyAndReferences(LintTestCase):
    def test_long_body(self):
        body = "# Title\n" + "A line.\n" * 520
        self.assertIn("body-long", codes(self.lint(body=body)))

    def test_empty_body(self):
        self.assertIn("body-empty", codes(self.lint(body="\n")))

    def test_missing_linked_reference_is_an_error(self):
        found = self.lint(body="See [the guide](references/guide.md).\n")
        self.assertIn(("error", "reference-missing"), {(f.level, f.code) for f in found})

    def test_existing_reference_is_fine(self):
        found = self.lint(body="See [the guide](references/guide.md). Run `python scripts/go.py`.\n",
                          files={"references/guide.md": "# Guide\n", "scripts/go.py": "print('hi')\n"})
        self.assertEqual(found, [])

    def test_missing_bare_script_is_a_warning(self):
        found = self.lint(body="Run `python scripts/missing.py` first.\n")
        self.assertIn(("warn", "reference-missing"), {(f.level, f.code) for f in found})

    def test_web_links_and_anchors_are_ignored(self):
        found = self.lint(body="[docs](https://example.com/references/x.md) and [top](#steps).\n")
        self.assertEqual(found, [])

    def test_nested_reference(self):
        found = self.lint(body="See [a](references/a.md).\n",
                          files={"references/a.md": "# A\nSee [b](b.md).\n", "references/b.md": "# B\n"})
        self.assertIn("nested-reference", codes(found))

    def test_long_reference_without_contents(self):
        found = self.lint(body="See [a](references/a.md).\n",
                          files={"references/a.md": "# A\n" + "text\n" * 120})
        self.assertIn("reference-no-toc", codes(found))

    def test_long_reference_with_contents(self):
        found = self.lint(body="See [a](references/a.md).\n",
                          files={"references/a.md": "# A\n## Contents\n- One\n" + "text\n" * 120})
        self.assertEqual(found, [])

    def test_windows_path(self):
        found = self.lint(body="Run scripts\\go.py\n", files={"scripts/go.py": ""})
        self.assertIn("windows-path", codes(found))

    def test_reference_outside_the_skill(self):
        (self.tmp / "shared.md").write_text("x", encoding="utf-8")
        self.assertIn("reference-outside", codes(self.lint(body="See [shared](../shared.md).\n")))

    def test_todo_in_body(self):
        self.assertIn("placeholder-body", codes(self.lint(body="# T\n\nTODO write steps\n")))


class TestSecrets(LintTestCase):
    # Fake values are assembled at runtime so this file never contains a real-looking key.
    FAKE_GITHUB = "gh" + "p_" + "a1B2c3D4" * 5
    FAKE_AWS = "AK" + "IA" + "Q" * 16

    def test_finds_and_masks_a_token(self):
        found = self.lint(files={"scripts/upload.py": f'TOKEN = "{self.FAKE_GITHUB}"\n'})
        secrets = [f for f in found if f.code == "secret"]
        self.assertEqual(len(secrets), 1)
        self.assertEqual((secrets[0].file, secrets[0].line), ("scripts/upload.py", 1))
        self.assertNotIn(self.FAKE_GITHUB, secrets[0].message)

    def test_finds_a_key_in_skill_md(self):
        found = self.lint(body=f"Use the key {self.FAKE_AWS} to sign in.\n")
        self.assertIn("secret", codes(found))

    def test_private_key_block(self):
        header = "-----BEGIN " + "RSA PRIVATE KEY-----"
        self.assertIn("secret", codes(self.lint(files={"assets/id_rsa": header + "\nabc\n"})))

    def test_placeholders_are_not_secrets(self):
        found = self.lint(files={"references/setup.md": 'api_key = "your-api-key-goes-here"\n'})
        self.assertEqual(found, [])

    def test_ignore_marker(self):
        line = f'EXAMPLE = "{self.FAKE_GITHUB}"  # skill-lint: ignore\n'
        self.assertEqual(self.lint(files={"scripts/demo.py": line}), [])


class TestDiscoveryAndCli(LintTestCase):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = skill_lint.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_root_skips_synced_and_plain_folders(self):
        make_skill(self.tmp, "summarizing-meetings")
        make_skill(self.tmp / "synced", "from-claude-ai")
        (self.tmp / "notes").mkdir()
        skills, notes = skill_lint.find_skills(self.tmp)
        self.assertEqual([s.name for s in skills], ["summarizing-meetings"])
        self.assertTrue(any("synced" in n for n in notes))
        self.assertTrue(any("notes" in n for n in notes))

    def test_exit_codes(self):
        make_skill(self.tmp, "summarizing-meetings")
        self.assertEqual(self.run_cli(str(self.tmp))[0], 0)
        make_skill(self.tmp, "broken", frontmatter="name: broken\n")
        code, out, _ = self.run_cli(str(self.tmp))
        self.assertEqual(code, 1)
        self.assertIn("description-missing", out)

    def test_strict_fails_on_warnings(self):
        make_skill(self.tmp, "summarizing-meetings", frontmatter=f"description: {GOOD_DESC}\n")
        self.assertEqual(self.run_cli(str(self.tmp))[0], 0)
        self.assertEqual(self.run_cli(str(self.tmp), "--strict")[0], 1)

    def test_missing_path_is_usage_error(self):
        self.assertEqual(self.run_cli(str(self.tmp / "nope"))[0], 2)

    def test_listing_size_line_for_many_skills(self):
        make_skill(self.tmp, "summarizing-meetings")
        make_skill(self.tmp, "writing-notes", frontmatter=f"name: writing-notes\ndescription: {GOOD_DESC}\n")
        _, out, _ = self.run_cli(str(self.tmp))
        self.assertIn(f"{2 * len(GOOD_DESC):,} characters", out)


if __name__ == "__main__":
    unittest.main()
