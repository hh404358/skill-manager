"""Tests for skill_manager.core.

Run from project root with:
    python -m unittest tests.test_core
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from skill_manager.core import (
    build_skill_info,
    delete_files,
    diff_directories,
    format_size,
    get_skill_detail,
    is_text_file,
    parse_frontmatter,
    safe_path,
    save_uploaded_file,
    sync_directories,
    walk_directory,
)


class TestSafePath(unittest.TestCase):
    def test_allows_path_inside_home(self):
        # A path under the current working directory should be inside home.
        path = str(Path.cwd())
        self.assertEqual(safe_path(path).resolve(), Path(path).resolve())

    def test_rejects_path_outside_home(self):
        # Windows system paths are outside the user home.
        if os.name == "nt":
            with self.assertRaises(ValueError):
                safe_path("C:\\Windows\\System32")
        else:
            with self.assertRaises(ValueError):
                safe_path("/etc")


class TestFormatSize(unittest.TestCase):
    def test_bytes(self):
        self.assertEqual(format_size(0), "0 B")
        self.assertEqual(format_size(512), "512 B")

    def test_kilobytes(self):
        self.assertTrue(format_size(1536).endswith(" KB"))

    def test_megabytes(self):
        self.assertTrue(format_size(2 * 1024 * 1024).endswith(" MB"))


class TestParseFrontmatter(unittest.TestCase):
    def test_parses_yaml_like_frontmatter(self):
        text = '---\nname: foo\ndescription: "bar baz"\n---\n# Body\nhello'
        meta, body = parse_frontmatter(text)
        self.assertEqual(meta["name"], "foo")
        self.assertEqual(meta["description"], "bar baz")
        self.assertEqual(body, "# Body\nhello")

    def test_no_frontmatter(self):
        text = "# Hello\nworld"
        meta, body = parse_frontmatter(text)
        self.assertEqual(meta, {})
        self.assertEqual(body, text)


class TestIsTextFile(unittest.TestCase):
    def test_python_is_text(self):
        self.assertTrue(is_text_file(Path("test.py")))

    def test_unknown_extension_by_content(self):
        with tempfile.NamedTemporaryFile(delete=False, suffix=".xyz") as f:
            f.write(b"hello world")
            path = Path(f.name)
        try:
            self.assertTrue(is_text_file(path))
        finally:
            path.unlink()

    def test_binary_detected(self):
        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as f:
            f.write(b"\x00\x01\x02\x03")
            path = Path(f.name)
        try:
            self.assertFalse(is_text_file(path))
        finally:
            path.unlink()


class TestDiffAndSync(unittest.TestCase):
    def setUp(self):
        self.left = Path(tempfile.mkdtemp())
        self.right = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.left, ignore_errors=True)
        shutil.rmtree(self.right, ignore_errors=True)

    def test_identical_directories(self):
        (self.left / "a.txt").write_text("same")
        shutil.copytree(self.left, self.right, dirs_exist_ok=True)
        result = diff_directories(self.left, self.right)
        self.assertTrue(result["identical"])
        self.assertEqual(len(result["only_left"]), 0)
        self.assertEqual(len(result["only_right"]), 0)
        self.assertEqual(len(result["different"]), 0)

    def test_only_left_and_right(self):
        (self.left / "left.txt").write_text("left")
        (self.right / "right.txt").write_text("right")
        result = diff_directories(self.left, self.right)
        self.assertFalse(result["identical"])
        self.assertEqual([f["path"] for f in result["only_left"]], ["left.txt"])
        self.assertEqual([f["path"] for f in result["only_right"]], ["right.txt"])

    def test_different_content(self):
        (self.left / "a.txt").write_text("alpha")
        (self.right / "a.txt").write_text("beta")
        result = diff_directories(self.left, self.right)
        self.assertEqual(len(result["different"]), 1)
        self.assertEqual(result["different"][0]["path"], "a.txt")
        self.assertTrue(result["different"][0]["is_text"])

    def test_sync_copies_and_updates(self):
        (self.left / "new.txt").write_text("new")
        (self.left / "changed.txt").write_text("left-v2")
        (self.right / "changed.txt").write_text("right-v1")
        (self.right / "old.txt").write_text("old")
        result = sync_directories(self.left, self.right)
        self.assertIn("new.txt", result["copied"])
        self.assertIn("changed.txt", result["updated"])
        self.assertFalse(result["dry_run"])
        self.assertTrue((self.right / "new.txt").exists())
        self.assertEqual((self.right / "new.txt").read_text(), "new")
        self.assertEqual((self.right / "changed.txt").read_text(), "left-v2")
        # Target-only file must not be deleted.
        self.assertTrue((self.right / "old.txt").exists())

    def test_sync_dry_run_does_not_modify(self):
        (self.left / "new.txt").write_text("new")
        result = sync_directories(self.left, self.right, dry_run=True)
        self.assertTrue(result["dry_run"])
        self.assertIn("new.txt", result["copied"])
        self.assertFalse((self.right / "new.txt").exists())


class TestDeleteFiles(unittest.TestCase):
    def setUp(self):
        self.target = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.target, ignore_errors=True)

    def test_deletes_existing_files(self):
        (self.target / "a.txt").write_text("a")
        result = delete_files(self.target, ["a.txt"])
        self.assertEqual(result["deleted"], ["a.txt"])
        self.assertFalse((self.target / "a.txt").exists())

    def test_dry_run_does_not_delete(self):
        (self.target / "a.txt").write_text("a")
        result = delete_files(self.target, ["a.txt"], dry_run=True)
        self.assertEqual(result["deleted"], ["a.txt"])
        self.assertTrue((self.target / "a.txt").exists())

    def test_refuses_directory(self):
        (self.target / "sub").mkdir()
        result = delete_files(self.target, ["sub"])
        self.assertEqual(len(result["failed"]), 1)
        self.assertTrue((self.target / "sub").exists())

    def test_rejects_path_escape(self):
        (self.target / "a.txt").write_text("a")
        result = delete_files(self.target, ["../a.txt"])
        self.assertEqual(len(result["failed"]), 1)


class TestUpload(unittest.TestCase):
    def setUp(self):
        self.target = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.target, ignore_errors=True)

    def test_uploads_file(self):
        result = save_uploaded_file(self.target, "uploaded.txt", b"hello")
        self.assertTrue(result["saved"])
        self.assertTrue((self.target / "uploaded.txt").exists())
        self.assertEqual((self.target / "uploaded.txt").read_bytes(), b"hello")

    def test_rejects_path_escape(self):
        result = save_uploaded_file(self.target, "../escaped.txt", b"x")
        self.assertFalse(result["saved"])
        self.assertIn("Invalid filename", result["error"])


class TestSkillInfo(unittest.TestCase):
    def setUp(self):
        self.skill_dir = Path(tempfile.mkdtemp())
        (self.skill_dir / "SKILL.md").write_text(
            '---\nname: test-skill\ndescription: "A test skill"\n---\n# Test\nBody'
        )
        (self.skill_dir / "scripts").mkdir()
        (self.skill_dir / "scripts" / "tool.py").write_text("print('ok')")

    def tearDown(self):
        shutil.rmtree(self.skill_dir, ignore_errors=True)

    def test_build_skill_info(self):
        info = build_skill_info(self.skill_dir)
        self.assertEqual(info["name"], "test-skill")
        self.assertEqual(info["description"], "A test skill")
        self.assertTrue(info["has_skill_md"])
        self.assertEqual(info["file_count"], 2)

    def test_get_skill_detail(self):
        detail = get_skill_detail(self.skill_dir)
        self.assertEqual(detail["name"], "test-skill")
        self.assertEqual(len(detail["files"]), 2)
        self.assertIn("# Test", detail["skill_md"])


class TestWalkDirectory(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_ignored_directories_excluded(self):
        (self.root / "__pycache__").mkdir()
        (self.root / "__pycache__" / "cache.pyc").write_bytes(b"x")
        (self.root / "valid.txt").write_text("ok")
        result = walk_directory(self.root)
        self.assertIn("valid.txt", result)
        self.assertNotIn("__pycache__/cache.pyc", result)


if __name__ == "__main__":
    unittest.main()
