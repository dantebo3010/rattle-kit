import json
import tempfile
import unittest
from pathlib import Path

from rattle_kit.checker import check
from rattle_kit.cli import main
from rattle_kit.scaffold import TEMPLATE_NAMES, scaffold


class ScaffoldTests(unittest.TestCase):
    def test_init_creates_full_scaffold(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "proj"
            created = scaffold(target)
            self.assertTrue(created)
            for name in ("AGENTS.md", "CLAUDE.md", "README.md", ".gitignore"):
                self.assertTrue((target / name).is_file(), name)
            for folder in ("contracts", "specs", "proofs", "src"):
                self.assertTrue((target / folder).is_dir(), folder)
            for name in TEMPLATE_NAMES:
                self.assertTrue((target / "contracts" / f"{name}.md").is_file(), name)

    def test_agent_brief_is_contract_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "proj"
            scaffold(target)
            brief = (target / "AGENTS.md").read_text(encoding="utf-8").lower()
            for phrase in (
                "skills/rattle",
                "skills/antt",
                "approval gate",
                "never weaken a contract",
                "assumption",
                "research preview",
                "production-safe",
            ):
                self.assertIn(phrase, brief)

    def test_init_refuses_non_empty_without_force(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "proj"
            target.mkdir()
            (target / "existing.txt").write_text("keep me", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                scaffold(target)
            scaffold(target, force=True)
            self.assertEqual(
                (target / "existing.txt").read_text(encoding="utf-8"), "keep me"
            )


class CheckTests(unittest.TestCase):
    def test_fresh_scaffold_passes_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "proj"
            scaffold(target)
            result = check(target)
            self.assertTrue(result.ok, result.findings)
            self.assertEqual(result.contracts_checked, len(TEMPLATE_NAMES))

    def test_every_template_has_required_sections(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "proj"
            scaffold(target)
            for name in TEMPLATE_NAMES:
                text = (target / "contracts" / f"{name}.md").read_text(encoding="utf-8")
                for heading in ("## Requires", "## Ensures", "## Assumptions"):
                    self.assertIn(heading, text, f"{name} missing {heading}")
                self.assertIn("research preview", text.lower(), name)

    def test_check_flags_missing_and_empty_sections(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "proj"
            scaffold(target)
            bad = target / "contracts" / "bad.md"
            bad.write_text(
                "# Contract: bad\n\n## Requires\n\nSomething.\n\n## Ensures\n",
                encoding="utf-8",
            )
            result = check(target)
            self.assertFalse(result.ok)
            codes = {(f.path, f.code) for f in result.findings}
            self.assertIn(("contracts/bad.md", "EMPTY_SECTION"), codes)
            self.assertIn(("contracts/bad.md", "MISSING_SECTION"), codes)

    def test_check_flags_incomplete_scaffold(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = check(Path(tmp))
            self.assertFalse(result.ok)
            codes = {f.code for f in result.findings}
            self.assertIn("MISSING_FILE", codes)
            self.assertIn("MISSING_DIR", codes)


class CliTests(unittest.TestCase):
    def test_init_then_check_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = str(Path(tmp) / "proj")
            self.assertEqual(main(["init", target]), 0)
            self.assertEqual(main(["check", target]), 0)
            # Second init without --force is refused.
            self.assertEqual(main(["init", target]), 1)
            self.assertEqual(main(["init", target, "--force"]), 0)

    def test_check_json_output(self, capsys=None):
        # unittest has no capsys; capture via contextlib instead.
        import contextlib
        import io

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "proj"
            scaffold(target)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = main(["check", str(target), "--json"])
            self.assertEqual(code, 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["contracts_checked"], len(TEMPLATE_NAMES))
            self.assertEqual(payload["findings"], [])

    def test_check_missing_path_exit_2(self):
        self.assertEqual(main(["check", "/nonexistent/rattle-kit-proj"]), 2)


if __name__ == "__main__":
    unittest.main()


class FileUploadTemplateTests(unittest.TestCase):
    def test_file_upload_template_covers_upload_risks(self):
        self.assertIn("file-upload", TEMPLATE_NAMES)
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "proj"
            scaffold(target)
            text = (
                target / "contracts" / "file-upload.md"
            ).read_text(encoding="utf-8").lower()
            for phrase in (
                "filename sanitisation",
                "size limits",
                "content-type validation",
                "never execute",
                "quota",
                "nosniff",
            ):
                self.assertIn(phrase, text)
