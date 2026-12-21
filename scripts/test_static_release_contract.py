import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("static_release_contract", ROOT / "deploy/scripts/static_release.py")
static_release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(static_release)


def make_package(parent: Path, release_id: str, html: str) -> Path:
    package = parent / release_id
    package.mkdir()
    (package / "index.html").write_text(html)
    (package / "assets").mkdir()
    (package / "assets/app.js").write_text("safe bundle")
    (package / ".vite").mkdir()
    (package / ".vite/manifest.json").write_text("{}")
    files = {p.relative_to(package).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in package.rglob("*") if p.is_file()}
    (package / "release.json").write_text(json.dumps({
        "format": 1, "app": "tourist", "release_id": release_id,
        "build_mode": "licensed-showcase", "showcase_verified": True,
        "required_backend_capabilities": [], "files": files,
    }))
    return package


class StaticReleaseContractTest(unittest.TestCase):
    def test_publish_and_rollback_do_not_merge_legacy_assets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            backend = root / "backend.json"
            backend.write_text(json.dumps({"image_digest": "sha256:" + "a" * 64,
                                           "source_sha": "abcdef0123456789", "schema_head": "x", "capabilities": []}))
            source = root / "packages"
            source.mkdir()
            first = make_package(source, "first", "first")
            second = make_package(source, "second", "second")
            web = root / "web"
            static_release.publish(web, first, backend, "tourist", root / "lock")
            (web / "legacy.txt").write_text("legacy")
            static_release.publish(web, second, backend, "tourist", root / "lock")
            self.assertEqual((web / "current" / "index.html").read_text(), "second")
            self.assertFalse((web / "current" / "legacy.txt").exists())
            self.assertTrue((web / "legacy.txt").is_file())
            static_release.rollback(web, "first", backend, "tourist", root / "lock")
            self.assertEqual((web / "current" / "index.html").read_text(), "first")

    def test_legacy_current_directory_is_rejected_without_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source"
            source.mkdir()
            package = make_package(source, "candidate", "safe")
            web = root / "web"
            (web / "current").mkdir(parents=True)
            old = web / "current" / "keep.png"
            old.write_bytes(b"keep")
            with self.assertRaisesRegex(static_release.ReleaseError, "legacy current directory"):
                static_release._current(web)
            self.assertEqual(old.read_bytes(), b"keep")

    def test_nested_release_json_is_not_exempt_from_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            package = make_package(root, "candidate", "safe")
            nested = package / "assets/release.json"
            nested.write_text("{}")
            with self.assertRaisesRegex(static_release.ReleaseError, "unmanifested or missing"):
                static_release._manifest(package)


if __name__ == "__main__":
    unittest.main()
