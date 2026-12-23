import importlib.util
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from datetime import date
from pathlib import Path

scripts = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(scripts))
spec = importlib.util.spec_from_file_location("ops_demo", scripts / "ops_demo.py")
demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)


class DemoSafetyTests(unittest.TestCase):
    def test_reject_unknown_and_identity_mismatch(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            db = root / demo.DB
            db.write_bytes(b"existing content")
            with self.assertRaises(ValueError):
                demo.checked_dir(root)
            self.assertEqual(db.read_bytes(), b"existing content")
            with self.assertRaises(ValueError):
                demo.create(root)
            p = demo.create(root / "owned")
            with sqlite3.connect(p / demo.DB) as conn:
                conn.execute("UPDATE ops_demo_identity SET instance_id='other'")
            with self.assertRaises(ValueError):
                demo.checked_dir(p)

    def test_reject_symlink_and_hardlink(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            p = demo.create(root / "owned")
            (root / "alias").symlink_to(p, target_is_directory=True)
            with self.assertRaises(ValueError):
                demo.checked_dir(root / "alias")
            with self.assertRaises(ValueError):
                demo.create(root / "alias" / "unsafe")
            import os
            os.link(p / demo.DB, root / "other.sqlite")
            with self.assertRaises(ValueError):
                demo.checked_dir(p)

    def test_lock_excludes_reset_during_server(self):
        with tempfile.TemporaryDirectory() as temp:
            p = demo.create(Path(temp).resolve() / "owned")
            with demo.lock_demo(p, False):
                with self.assertRaises(ValueError):
                    demo.lock_demo(p, True)

    def test_child_keeps_lock_after_supervisor_releases_its_descriptor(self):
        with tempfile.TemporaryDirectory() as temp:
            p = demo.create(Path(temp).resolve() / "owned")
            with demo.lock_demo(p, True) as guard:
                child = subprocess.Popen(
                    [sys.executable, "-c", "input()"], stdin=subprocess.PIPE,
                    pass_fds=(guard.fileno(),),
                )
            try:
                with self.assertRaisesRegex(ValueError, "in use"):
                    demo.reset(p, date(2026, 12, 24), "light")
            finally:
                child.communicate(b"\n", timeout=5)
            with demo.lock_demo(p, True):
                pass

    def test_no_credentials_in_inherited_environment(self):
        import os
        os.environ["LLM_API_KEY"] = "must-not-leak"
        try:
            with tempfile.TemporaryDirectory() as temp:
                env = demo.environment(demo.create(Path(temp).resolve() / "owned"))
            self.assertNotIn("LLM_API_KEY", env)
            self.assertEqual(env["ENABLE_SAMPLE_DATA"], "false")
            self.assertEqual(env["ADMIN_DEMO_MODE"], "true")
        finally:
            del os.environ["LLM_API_KEY"]

    def test_reset_failure_keeps_original_database(self):
        with tempfile.TemporaryDirectory() as temp:
            p = demo.create(Path(temp).resolve() / "owned")
            before = (p / demo.DB).read_bytes()
            with patch.object(demo, "migrate", side_effect=RuntimeError("failed")):
                with self.assertRaises(RuntimeError):
                    demo.reset(p, date(2026, 12, 24), "light")
            self.assertEqual(before, (p / demo.DB).read_bytes())
            demo.checked_dir(p)

    def test_reset_rejects_sidecar(self):
        with tempfile.TemporaryDirectory() as temp:
            p = demo.create(Path(temp).resolve() / "owned")
            (p / (demo.DB + "-wal")).write_bytes(b"unknown")
            with self.assertRaises(ValueError):
                demo.reset(p, date(2026, 12, 24), "light")


if __name__ == "__main__":
    unittest.main()
