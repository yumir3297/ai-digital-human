import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SPEC = importlib.util.spec_from_file_location("static_release_contract", ROOT / "deploy/scripts/static_release.py")
static_release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(static_release)
LEAFLET_LICENSE = ROOT / "frontend/node_modules/leaflet/LICENSE"
LEAFLET_PATH = "licenses/Leaflet-BSD-2-Clause.txt"
NOTICE_MAP_PATH = ROOT / "scripts/third_party_notice_sources.json"
LOCK_PATH = ROOT / "frontend/package-lock.json"


def load_notice_map() -> dict:
    return json.loads(NOTICE_MAP_PATH.read_text(encoding="utf-8"))


def expected_fixture_modules(app: str) -> list[str]:
    evidence = load_notice_map()
    modules = []
    for lock_path, spec in sorted(evidence["packages"].items()):
        if app in spec.get("apps", []):
            modules.append(f"/fixture/{lock_path}/index.js")
    for spec in evidence["generated_runtime"].values():
        if app in spec.get("apps", []):
            for marker in spec.get("virtual_markers", []):
                modules.append(f"virtual:{marker}")
    return modules


def write_inventory_fixture(dist: Path, app: str) -> dict:
    (dist / ".vite").mkdir(parents=True)
    (dist / "assets").mkdir()
    (dist / ".vite/manifest.json").write_text("{}")
    (dist / "assets/app.js").write_text("fixture bundle")
    (dist / "index.html").write_text("<main>test</main>")
    inventory = {"format": 1, "chunks": [
        {"file": "assets/app.js", "modules": expected_fixture_modules(app)},
    ]}
    (dist / ".vite/module-inventory.json").write_text(json.dumps(inventory))
    return inventory


def refresh_files(package: Path) -> None:
    manifest = json.loads((package / "release.json").read_text())
    manifest["files"] = {
        p.relative_to(package).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(package.rglob("*"))
        if p.is_file() and p.relative_to(package).as_posix() != "release.json"
    }
    (package / "release.json").write_text(json.dumps(manifest))


def make_new_format_package(parent: Path, release_id: str, app: str = "tourist") -> Path:
    evidence = load_notice_map()
    lock = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
    package = parent / release_id
    package.mkdir(parents=True)
    (package / "index.html").write_text("<main>new-format</main>")
    (package / "assets").mkdir()
    (package / "assets/app.js").write_text("new-format bundle")
    (package / ".vite").mkdir()
    (package / ".vite/manifest.json").write_text("{}")
    (package / ".vite/module-inventory.json").write_text(json.dumps({
        "format": 1, "chunks": [{"file": "assets/app.js", "modules": expected_fixture_modules(app)}]
    }))
    notices, pending, dependencies = [], [], []

    def add_material_materials(spec: dict) -> list[dict]:
        materials = []
        for material in spec["materials"]:
            source = ROOT / material["source"]
            destination = package / "licenses" / material["filename"]
            destination.parent.mkdir(exist_ok=True)
            shutil.copyfile(source, destination)
            digest = hashlib.sha256(destination.read_bytes()).hexdigest()
            if digest != material["sha256"]:
                raise AssertionError(f"fixture material hash mismatch: {material['filename']}")
            materials.append({
                "path": f"licenses/{material['filename']}",
                "sha256": digest,
                "source": material["source"],
                "source_sha256": material["sha256"],
            })
        return materials

    def add_notice(name, version, spec, lock_path=None, installed_name=None, license_declared=None,
                   carrier_lock_paths=None, embedded_in=None) -> None:
        record = {
            "name": name,
            "version": version,
            "license_declared": license_declared,
            "source_kind": spec["source_kind"],
            "materials": add_material_materials(spec),
        }
        if lock_path is not None:
            record["lock_path"] = lock_path
            record["installed_name"] = installed_name
        if carrier_lock_paths is not None:
            record["carrier_lock_paths"] = carrier_lock_paths
            record["embedded_in"] = embedded_in
        reason = spec.get("license_review_pending") or spec.get("license_status")
        if reason:
            if isinstance(reason, list):
                reason = "; ".join(str(item) for item in reason)
            record["license_review_pending"] = reason
            pending.append({"name": name, "version": version, "lock_path": lock_path, "reason": reason})
        notices.append(record)

    runtime_paths = []
    for lock_path, spec in sorted(evidence["packages"].items()):
        if app not in spec.get("apps", []):
            continue
        runtime_paths.append(lock_path)
        name = lock_path.removeprefix("node_modules/")
        license_declared = lock["packages"][lock_path].get("license")
        dependencies.append({
            "name": name, "version": spec["version"], "lock_path": lock_path,
            "installed_name": spec["installed_name"], "license_declared": license_declared,
        })
        add_notice(name, spec["version"], spec, lock_path=lock_path,
                   installed_name=spec["installed_name"], license_declared=license_declared)
    virtual_modules = set()
    for lock_path, spec in sorted(evidence["generated_runtime"].items()):
        if app not in spec.get("apps", []):
            continue
        virtual_modules.update(spec.get("virtual_markers", []))
        add_notice(spec["name"], spec["version"], spec, lock_path=lock_path,
                   installed_name=spec["installed_name"],
                   license_declared=spec.get("license_declared"))
    for name, spec in sorted(evidence["embedded_runtime"].items()):
        if app not in spec.get("apps", []):
            continue
        triggers = spec.get("trigger_lock_paths") or []
        if not any(trigger in runtime_paths for trigger in triggers):
            continue
        add_notice(spec.get("name", name), spec["version"], spec,
                   license_declared=spec.get("license_declared"),
                   carrier_lock_paths=list(triggers), embedded_in=spec.get("embedded_in"))
    files = {
        p.relative_to(package).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in package.rglob("*") if p.is_file()
    }
    manifest = {
        "format": 1, "app": app, "release_id": release_id, "source_sha": "abcdef0123456",
        "build_mode": "licensed-showcase", "purpose": "private", "showcase_verified": True,
        "build_tool": {"name": "Vite", "version": lock["packages"]["node_modules/vite"]["version"]},
        "evidence": {
            "lock_sha256": hashlib.sha256(LOCK_PATH.read_bytes()).hexdigest(),
            "materials_manifest": "scripts/third_party_notice_sources.json",
            "materials_manifest_sha256": hashlib.sha256(NOTICE_MAP_PATH.read_bytes()).hexdigest(),
            "notice_basis": {
                "app_notes": evidence.get("supplemental_basis", {}).get(app, []),
                "runtime_packages": [
                    {"name": item["name"], "version": item["version"],
                     "lock_path": item["lock_path"], "installed_name": item["installed_name"]}
                    for item in notices if item["source_kind"] == "runtime-package"
                ],
                "generated_runtime": [
                    {"name": item["name"], "version": item["version"],
                     "lock_path": item["lock_path"], "installed_name": item["installed_name"]}
                    for item in notices if item["source_kind"] == "generated-runtime"
                ],
                "embedded_runtime": [
                    {"name": item["name"], "version": item["version"],
                     "carrier_lock_paths": item.get("carrier_lock_paths", []),
                     "embedded_in": item.get("embedded_in")}
                    for item in notices if item["source_kind"] == "embedded-runtime"
                ],
            },
        },
        "production_dependencies": dependencies,
        "provenance": {
            "method": "minimal independent contract fixture",
            "chunks": {"assets/app.js": files["assets/app.js"]},
            "virtual_modules": sorted(virtual_modules),
            "unresolved": [],
        },
        "third_party_notices": notices,
        "license_review_pending": pending,
        "required_backend_capabilities": [],
        "files": files,
    }
    (package / "release.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    return package


def make_package(parent: Path, release_id: str, html: str, notice_style: str | None = None,
                 app: str = "tourist") -> Path:
    package = parent / release_id
    package.mkdir()
    (package / "index.html").write_text(html)
    (package / "assets").mkdir()
    (package / "assets/app.js").write_text("safe bundle")
    (package / ".vite").mkdir()
    notices = []
    if notice_style:
        (package / "licenses").mkdir()
        shutil.copyfile(LEAFLET_LICENSE, package / LEAFLET_PATH)
        digest = hashlib.sha256((package / LEAFLET_PATH).read_bytes()).hexdigest()
        if notice_style == "legacy":
            notices = [{"name": "Leaflet", "license": "BSD-2-Clause", "path": LEAFLET_PATH}]
        else:
            notices = [{"name": "Leaflet", "license": "BSD-2-Clause", "path": LEAFLET_PATH,
                        "materials": [{"path": LEAFLET_PATH, "sha256": digest}]}]
    (package / ".vite/manifest.json").write_text("{}")
    files = {p.relative_to(package).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in package.rglob("*") if p.is_file()}
    (package / "release.json").write_text(json.dumps({
        "format": 1, "app": app, "release_id": release_id,
        "build_mode": "licensed-showcase", "showcase_verified": True,
        "third_party_notices": notices,
        "required_backend_capabilities": [], "files": files,
    }))
    return package


def update_manifest(package: Path, **changes) -> dict:
    manifest = json.loads((package / "release.json").read_text())
    manifest.update(changes)
    (package / "release.json").write_text(json.dumps(manifest))
    return manifest


class StaticReleaseContractTest(unittest.TestCase):
    def test_release_input_output_overlap_is_rejected_without_writing_into_dist(self):
        from scripts import package_frontend_release as packager
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dist = root / "dist"
            dist.mkdir()
            marker = dist / "keep.txt"
            marker.write_text("unchanged")
            output = dist / "nested-release"
            with self.assertRaisesRegex(ValueError, "separate, non-overlapping"):
                packager.package("admin", "nested", dist, output, "abcdef0")
            self.assertEqual(marker.read_text(), "unchanged")
            self.assertFalse(output.exists())

    def test_sibling_site_and_protected_dist_outputs_are_rejected_without_writes(self):
        from scripts import package_frontend_release as packager
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            protected = root / "frontend/dist/admin"
            protected.mkdir(parents=True)
            marker = protected / "keep.txt"
            marker.write_text("unchanged")
            dist = root / "scripts/tests/fixtures/tourist/probe/dist"
            dist.mkdir(parents=True)
            (dist / "index.html").write_text("ok")
            old_root = packager.ROOT
            packager.ROOT = root
            try:
                with self.assertRaisesRegex(ValueError, "protected frontend/dist"):
                    packager.package("tourist", "probe", dist, root / "frontend/dist/admin/release", "abcdef0")
                with self.assertRaisesRegex(ValueError, "another site"):
                    packager.package("tourist", "probe", dist, root / "scripts/tests/fixtures/admin/release", "abcdef0")
                with self.assertRaisesRegex(ValueError, "dist path must match"):
                    packager.package("tourist", "probe", root / "frontend/dist/admin", root / "release", "abcdef0")
            finally:
                packager.ROOT = old_root
            self.assertEqual(marker.read_text(), "unchanged")
            self.assertFalse((root / "frontend/dist/admin/release").exists())
            self.assertFalse((root / "scripts/tests/fixtures/admin/release").exists())
            self.assertFalse((root / "release").exists())

    def test_explicit_external_packaging_is_rejected_without_artifact(self):
        from scripts import package_frontend_release as packager
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dist = root / "dist"
            dist.mkdir()
            marker = dist / "keep.txt"
            marker.write_text("unchanged")
            output = root / "release"
            with self.assertRaisesRegex(ValueError, "external distribution is not enabled"):
                packager.package("tourist", "external-probe", dist, output, "abcdef0", purpose="external")
            self.assertEqual(marker.read_text(), "unchanged")
            self.assertFalse(output.exists())

    def test_private_package_materials_from_fixed_version_mapping(self):
        from scripts import package_frontend_release as packager
        root = ROOT / "scripts/tests/fixtures/admin/package-contract"
        root.parent.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(root, ignore_errors=True)
        dist = root / "dist"
        (dist / ".vite").mkdir(parents=True)
        (dist / "assets").mkdir()
        (dist / ".vite/manifest.json").write_text("{}")
        (dist / "assets/vendor.js").write_text("vendor")
        (dist / ".vite/module-inventory.json").write_text(json.dumps({"format": 1, "chunks": [
            {"file": "assets/vendor.js", "modules": expected_fixture_modules("admin")}
        ]}))
        (dist / "index.html").write_text("<main>test</main>")
        output = root / "release"
        try:
            result = packager.package("admin", "material-contract", dist, output, "abcdef0")
            release = json.loads((result / "release.json").read_text())
            paths = {m["path"] for n in release["third_party_notices"] for m in n["materials"]}
            self.assertIn("licenses/echarts-6.1.0-NOTICE.txt", paths)
            self.assertIn("licenses/echarts-6.1.0-LICENSE-d3.txt", paths)
            self.assertIn("licenses/tslib-2.3.0-CopyrightNotice.txt", paths)
            self.assertIn("licenses/elemefe-element-v2-2.15.14-LICENSE.txt", paths)
            self.assertIn("licenses/zrender-6.1.0-rendered-source-copyright-excerpt.txt", paths)
            self.assertIn("licenses/popperjs-core-2.11.8-LICENSE.md", paths)
            popper = next(n for n in release["third_party_notices"] if n["name"] == "@popperjs/core")
            self.assertEqual(popper["lock_path"], "node_modules/@popperjs/core")
            self.assertEqual(popper["installed_name"], "@sxzz/popperjs-es")
            self.assertEqual(popper["version"], "2.11.8")
            self.assertFalse(any(n["name"] == "dompurify" for n in release["third_party_notices"]))
            self.assertNotIn(str(ROOT), json.dumps(release))
            for notice in release["third_party_notices"]:
                for material in notice["materials"]:
                    packaged = result / material["path"]
                    self.assertTrue(packaged.is_file())
                    self.assertEqual(hashlib.sha256(packaged.read_bytes()).hexdigest(), material["sha256"])
            self.assertEqual(release["evidence"]["lock_sha256"],
                             hashlib.sha256((ROOT / "frontend/package-lock.json").read_bytes()).hexdigest())
            self.assertEqual(
                release["evidence"]["materials_manifest_sha256"],
                hashlib.sha256((ROOT / "scripts/third_party_notice_sources.json").read_bytes()).hexdigest())
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_private_tourist_notices_keep_dompurify_pending_and_embedded_runtime(self):
        from scripts import package_frontend_release as packager
        root = ROOT / "scripts/tests/fixtures/tourist/package-contract"
        root.parent.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(root, ignore_errors=True)
        dist = root / "dist"
        (dist / ".vite").mkdir(parents=True)
        (dist / "assets").mkdir()
        (dist / ".vite/manifest.json").write_text("{}")
        (dist / "assets/app.js").write_text("bundle")
        (dist / ".vite/module-inventory.json").write_text(json.dumps({"format": 1, "chunks": [
            {"file": "assets/app.js", "modules": expected_fixture_modules("tourist")}
        ]}))
        (dist / "index.html").write_text("<main>test</main>")
        try:
            result = packager.package("tourist", "tourist-contract", dist, root / "release", "abcdef0")
            release = json.loads((result / "release.json").read_text())
            names = {n["name"] for n in release["third_party_notices"]}
            self.assertTrue({"dompurify", "leaflet", "vite", "@vitejs/plugin-vue",
                             "@babel/helpers", "regenerator-runtime"} <= names)
            pending = release["license_review_pending"]
            dompurify = [item for item in pending if item.get("name") == "dompurify"]
            self.assertEqual(len(dompurify), 1)
            self.assertIn("Apache-2.0", dompurify[0]["reason"])
            self.assertIn("MPL-2.0", dompurify[0]["reason"])
            self.assertTrue(any("license_review_pending" in n for n in release["third_party_notices"]
                                if n["name"] == "dompurify"))
            self.assertNotIn(str(ROOT), json.dumps(release))
            basis = release["evidence"]["notice_basis"]
            self.assertTrue(any(item["name"] == "@babel/helpers" for item in basis["embedded_runtime"]))
            self.assertTrue(any(item["name"] == "vite" for item in basis["generated_runtime"]))
            embedded_paths = {m["path"] for n in release["third_party_notices"]
                              if n.get("source_kind") == "embedded-runtime" for m in n["materials"]}
            self.assertIn("licenses/babel-helpers-7.29.20-LICENSE.txt", embedded_paths)
            self.assertIn("licenses/dompurify-3.5.2-regenerator-copyright.txt", embedded_paths)
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_source_map_artifact_is_rejected_by_packager(self):
        from scripts import package_frontend_release as packager
        root = ROOT / "scripts/tests/fixtures/tourist/sourcemap-probe"
        root.parent.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(root, ignore_errors=True)
        try:
            dist = root / "dist"
            (dist / ".vite").mkdir(parents=True)
            (dist / "index.html").write_text("ok")
            (dist / ".vite/manifest.json").write_text("{}")
            (dist / "assets").mkdir()
            (dist / "assets/app.js").write_text("ok")
            (dist / "assets/app.js.map").write_text("{}")
            with self.assertRaisesRegex(ValueError, "unapproved asset extension"):
                packager.package("tourist", "map-probe", dist, root / "release", "abcdef0")
            self.assertFalse((root / "release").exists())
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_packager_rejects_empty_incomplete_inventory_and_missing_expected_materials(self):
        from scripts import package_frontend_release as packager
        root = ROOT / "scripts/tests/fixtures/tourist/inventory-probe"
        root.parent.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(root, ignore_errors=True)
        try:
            dist = root / "dist"
            (dist / ".vite").mkdir(parents=True)
            (dist / "assets").mkdir()
            (dist / ".vite/manifest.json").write_text("{}")
            (dist / "assets/app.js").write_text("app")
            (dist / "assets/extra.js").write_text("extra")
            (dist / "index.html").write_text("<main>test</main>")
            valid_chunks = [
                {"file": "assets/app.js", "modules": expected_fixture_modules("tourist")},
                {"file": "assets/extra.js", "modules": ["<frontend>/src/extra.js"]},
            ]
            cases = []
            cases.append(("empty chunks", lambda inv: inv.update(chunks=[]),
                          "inventory has no chunks"))
            cases.append(("missing chunk record", lambda inv: inv["chunks"].pop(),
                          "does not cover every built JavaScript chunk"))
            cases.append(("empty chunk modules", lambda inv: inv["chunks"][1].update(modules=[]),
                          "invalid or empty chunk record"))
            def drop_one_runtime(inv):
                inv["chunks"][0]["modules"] = [m for m in inv["chunks"][0]["modules"]
                                               if "/node_modules/leaflet/" not in m]
            cases.append(("missing runtime package", drop_one_runtime,
                          "missing expected runtime package\\(s\\).*node_modules/leaflet"))
            def drop_all_runtime(inv):
                inv["chunks"][0]["modules"] = [m for m in inv["chunks"][0]["modules"]
                                               if "/node_modules/" not in m]
            cases.append(("all runtime modules removed", drop_all_runtime,
                          "missing expected runtime package"))
            def drop_generated_marker(inv):
                inv["chunks"][0]["modules"] = [m for m in inv["chunks"][0]["modules"]
                                               if "plugin-vue:export-helper" not in m]
            cases.append(("missing generated marker", drop_generated_marker,
                          "missing expected generated runtime markers: @vitejs/plugin-vue"))
            cases.append(("unexpected site package", lambda inv: inv["chunks"][0]["modules"].append(
                "/fixture/node_modules/echarts/index.js"), "unexpected runtime package"))
            for index, (label, mutate, pattern) in enumerate(cases):
                with self.subTest(label=label):
                    inventory = {"format": 1, "chunks": copy.deepcopy(valid_chunks)}
                    mutate(inventory)
                    (dist / ".vite/module-inventory.json").write_text(json.dumps(inventory))
                    output = root / f"release-{index}"
                    with self.assertRaisesRegex(ValueError, pattern):
                        packager.package("tourist", f"inventory-{index}", dist, output, "abcdef0")
                    self.assertFalse(output.exists())
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_packager_rejects_changed_notice_material_source_path_or_hash(self):
        from scripts import package_frontend_release as packager
        evidence = load_notice_map()
        lock = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
        tourist_specs = {key: spec for key, spec in evidence["packages"].items()
                         if "tourist" in spec.get("apps", [])}
        generated_specs = [spec for spec in evidence["generated_runtime"].values()
                           if "tourist" in spec.get("apps", [])]
        embedded_specs = [spec for spec in evidence["embedded_runtime"].values()
                          if "tourist" in spec.get("apps", [])]
        sources = {material["source"]
                   for spec in list(tourist_specs.values()) + generated_specs + embedded_specs
                   for material in spec["materials"]}
        for mutation in ("changed-source-path", "changed-source-hash", "changed-source-bytes"):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as tmp:
                fake_root = Path(tmp) / "repo"
                (fake_root / "scripts").mkdir(parents=True)
                mutated = copy.deepcopy(evidence)
                map_path = fake_root / "scripts/third_party_notice_sources.json"
                for relative in sources:
                    target = fake_root / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(ROOT / relative, target)
                leaflet_spec = mutated["packages"]["node_modules/leaflet"]
                material = leaflet_spec["materials"][0]
                if mutation == "changed-source-path":
                    material["source"] = "frontend/node_modules/leaflet/CHANGED-LICENSE"
                elif mutation == "changed-source-hash":
                    material["sha256"] = "0" * 64
                else:
                    (fake_root / material["source"]).write_text("tampered\n")
                map_path.write_text(json.dumps(mutated, indent=2) + "\n")
                dependencies = [
                    {"name": key.removeprefix("node_modules/"), "version": spec["version"],
                     "lock_path": key, "installed_name": spec["installed_name"],
                     "license_declared": lock["packages"][key].get("license")}
                    for key, spec in sorted(tourist_specs.items())
                ]
                provenance = {"virtual_modules": sorted({
                    marker for spec in generated_specs for marker in spec.get("virtual_markers", [])
                })}
                old_root = packager.ROOT
                packager.ROOT = fake_root
                try:
                    stage = fake_root / "stage"
                    stage.mkdir()
                    with self.assertRaisesRegex(ValueError, "trusted notice source missing or changed"):
                        packager.stage_notices("tourist", stage, dependencies, provenance)
                finally:
                    packager.ROOT = old_root

    def test_new_format_release_requires_complete_material_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = make_new_format_package(root, "base-tourist", "tourist")
            static_release._manifest(base)
            admin_base = make_new_format_package(root, "base-admin", "admin")
            static_release._manifest(admin_base)

            def copy_base(name: str = "mutated-tourist") -> Path:
                destination = root / name
                shutil.copytree(base, destination)
                update_manifest(destination, release_id=name)
                return destination

            def mutate_delete_all_notices():
                package = copy_base("delete-all-notices")
                shutil.rmtree(package / "licenses")
                update_manifest(package, third_party_notices=[], license_review_pending=[])
                refresh_files(package)
                return package

            def mutate_delete_notice_and_files():
                package = copy_base("delete-notice")
                manifest = json.loads((package / "release.json").read_text())
                notice = next(item for item in manifest["third_party_notices"] if item["name"] == "leaflet")
                for material in notice["materials"]:
                    (package / material["path"]).unlink()
                manifest["third_party_notices"].remove(notice)
                (package / "release.json").write_text(json.dumps(manifest))
                refresh_files(package)
                return package

            def mutate_clear_materials_array():
                package = copy_base("clear-materials")
                manifest = json.loads((package / "release.json").read_text())
                notice = next(item for item in manifest["third_party_notices"] if item["name"] == "leaflet")
                for material in notice["materials"]:
                    (package / material["path"]).unlink()
                notice["materials"] = []
                (package / "release.json").write_text(json.dumps(manifest))
                refresh_files(package)
                return package

            def mutate_delete_one_material():
                package = copy_base("delete-one-material")
                manifest = json.loads((package / "release.json").read_text())
                notice = next(item for item in manifest["third_party_notices"] if item["name"] == "dompurify")
                material = notice["materials"].pop()
                (package / material["path"]).unlink()
                (package / "release.json").write_text(json.dumps(manifest))
                refresh_files(package)
                return package

            def mutate_changed_material_bytes_and_hash():
                package = copy_base("changed-material-hash")
                manifest = json.loads((package / "release.json").read_text())
                notice = next(item for item in manifest["third_party_notices"] if item["name"] == "three")
                material = notice["materials"][0]
                target = package / material["path"]
                target.write_text("tampered license bytes\n")
                digest = hashlib.sha256(target.read_bytes()).hexdigest()
                material["sha256"] = digest
                material["source_sha256"] = digest
                (package / "release.json").write_text(json.dumps(manifest))
                refresh_files(package)
                return package

            def mutate_changed_material_path():
                package = copy_base("changed-material-path")
                manifest = json.loads((package / "release.json").read_text())
                notice = next(item for item in manifest["third_party_notices"] if item["name"] == "marked")
                material = notice["materials"][0]
                old_path = package / material["path"]
                new_path = package / "licenses/renamed-license.txt"
                old_path.rename(new_path)
                new_path.write_bytes(new_path.read_bytes())
                material["path"] = "licenses/renamed-license.txt"
                (package / "release.json").write_text(json.dumps(manifest))
                refresh_files(package)
                return package

            def mutate_clear_dependencies():
                package = copy_base("clear-dependencies")
                update_manifest(package, production_dependencies=[])
                return package

            def mutate_clear_provenance_chunks():
                package = copy_base("clear-chunks")
                manifest = json.loads((package / "release.json").read_text())
                manifest["provenance"]["chunks"] = {}
                (package / "release.json").write_text(json.dumps(manifest))
                return package

            def mutate_remove_generated_marker():
                package = copy_base("remove-marker")
                manifest = json.loads((package / "release.json").read_text())
                manifest["provenance"]["virtual_modules"] = [
                    item for item in manifest["provenance"]["virtual_modules"]
                    if "plugin-vue:export-helper" not in item
                ]
                (package / "release.json").write_text(json.dumps(manifest))
                return package

            def mutate_clear_pending():
                package = copy_base("clear-pending")
                manifest = json.loads((package / "release.json").read_text())
                manifest["license_review_pending"] = []
                for notice in manifest["third_party_notices"]:
                    notice.pop("license_review_pending", None)
                (package / "release.json").write_text(json.dumps(manifest))
                return package

            def mutate_drop_new_fields(name: str = "drop-new-fields"):
                package = copy_base(name)
                manifest = json.loads((package / "release.json").read_text())
                for key in ("evidence", "production_dependencies", "provenance",
                            "license_review_pending"):
                    manifest.pop(key, None)
                (package / "release.json").write_text(json.dumps(manifest))
                return package

            def mutate_drop_new_fields_and_purpose():
                package = mutate_drop_new_fields("drop-new-fields-purpose")
                manifest = json.loads((package / "release.json").read_text())
                manifest.pop("purpose", None)
                (package / "release.json").write_text(json.dumps(manifest))
                return package

            mutations = [
                ("delete all notices and materials", mutate_delete_all_notices,
                 "missing third-party notice records"),
                ("delete one notice record", mutate_delete_notice_and_files,
                 "missing required third-party notice: leaflet"),
                ("clear materials array", mutate_clear_materials_array,
                 "notice record is incomplete"),
                ("delete one material", mutate_delete_one_material,
                 "notice material missing or altered: dompurify"),
                ("change material bytes and hash", mutate_changed_material_bytes_and_hash,
                 "notice material missing or altered: three"),
                ("change material path", mutate_changed_material_path,
                 "notice material missing or altered: marked"),
                ("clear dependencies", mutate_clear_dependencies,
                 "no production dependency inventory"),
                ("clear provenance chunks", mutate_clear_provenance_chunks,
                 "no emitted chunk provenance"),
                ("remove generated marker", mutate_remove_generated_marker,
                 "missing expected generated runtime markers: @vitejs/plugin-vue"),
                ("clear pending marker", mutate_clear_pending,
                 "pending license"),
                ("drop four new fields", mutate_drop_new_fields,
                 "missing release evidence"),
                ("drop four new fields and purpose", mutate_drop_new_fields_and_purpose,
                 "missing release evidence"),
            ]
            for label, mutate, pattern in mutations:
                with self.subTest(label=label):
                    package = mutate()
                    with self.assertRaisesRegex(static_release.ReleaseError, pattern):
                        static_release._manifest(package)

            admin_bad = root / "admin-delete-notices"
            shutil.copytree(admin_base, admin_bad)
            shutil.rmtree(admin_bad / "licenses")
            update_manifest(admin_bad, release_id="admin-delete-notices",
                            third_party_notices=[], license_review_pending=[])
            refresh_files(admin_bad)
            with self.assertRaisesRegex(static_release.ReleaseError, "missing third-party notice records"):
                static_release._manifest(admin_bad)

    def test_malformed_new_format_and_inventory_json_return_rc2_without_traceback(self):
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            backend = root / "backend.json"
            backend.write_text(json.dumps({
                "image_digest": "sha256:" + "a" * 64,
                "source_sha": "abcdef0123456789", "schema_head": "x", "capabilities": [],
            }))
            base = make_new_format_package(root, "base", "tourist")
            index = 0
            for value in ([], {}):
                for field in ("notice-version", "pending-name"):
                    with self.subTest(malformed=field, value=value):
                        index += 1
                        package = root / f"malformed-{index}"
                        shutil.copytree(base, package)
                        manifest = json.loads((package / "release.json").read_text())
                        manifest["release_id"] = f"malformed-{index}"
                        if field == "notice-version":
                            manifest["third_party_notices"][0]["version"] = value
                            expected = "notice version is invalid"
                        else:
                            manifest["license_review_pending"][0]["name"] = value
                            expected = "pending license name is invalid"
                        (package / "release.json").write_text(json.dumps(manifest))
                        web = root / f"web-{index}"
                        result = subprocess.run([
                            sys.executable, str(ROOT / "deploy/scripts/static_release.py"), "publish",
                            "--web-root", str(web), "--release-dir", str(package),
                            "--backend-release", str(backend), "--app", "tourist",
                            "--lock-file", str(root / "private.lock"),
                        ], capture_output=True, text=True, env=env)
                        combined = result.stdout + result.stderr
                        self.assertEqual(result.returncode, 2, combined)
                        self.assertNotIn("Traceback", combined)
                        self.assertRegex(combined, expected)
                        self.assertFalse((web / "current").exists())
        fixture = ROOT / "scripts/tests/fixtures/tourist/json-boundary-probe"
        fixture.parent.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(fixture, ignore_errors=True)
        try:
            dist = fixture / "dist"
            (dist / ".vite").mkdir(parents=True)
            (dist / "assets").mkdir()
            (dist / ".vite/manifest.json").write_text("{}")
            (dist / "index.html").write_text("<main>json-boundary</main>")
            (dist / "assets/app.js").write_text("ok")
            cases = [
                ("[]", "unsupported production module inventory"),
                (json.dumps({"format": 1, "chunks": ["bad"]}), "invalid chunk record"),
                (json.dumps({"format": 1, "chunks": [[]]}), "invalid chunk record"),
                (json.dumps({"format": 1, "chunks": [
                    {"file": "assets/app.js", "modules": [{"bad": 1}]}]}), "invalid module source"),
            ]
            for index, (inventory, expected) in enumerate(cases):
                with self.subTest(inventory=inventory):
                    (dist / ".vite/module-inventory.json").write_text(inventory)
                    output = fixture / f"release-{index}"
                    result = subprocess.run([
                        sys.executable, str(ROOT / "scripts/package_frontend_release.py"),
                        "--app", "tourist", "--release-id", f"json-{index}",
                        "--dist", str(dist), "--output", str(output), "--source-sha", "abcdef0",
                    ], capture_output=True, text=True, env=env)
                    combined = result.stdout + result.stderr
                    self.assertEqual(result.returncode, 2, combined)
                    self.assertNotIn("Traceback", combined)
                    self.assertRegex(combined, expected)
                    self.assertFalse(output.exists())
        finally:
            shutil.rmtree(fixture, ignore_errors=True)

    def test_private_historical_leaflet_notice_is_hash_and_path_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            package = make_package(root, "legacy-leaflet", "safe", notice_style="legacy")
            static_release._manifest(package)
            good_notices = json.loads((package / "release.json").read_text())["third_party_notices"]
            update_manifest(package, third_party_notices=[
                {"name": "Leaflet", "license": "BSD-2-Clause", "path": "licenses/other.txt"}])
            with self.assertRaisesRegex(static_release.ReleaseError, "historical path"):
                static_release._manifest(package)
            update_manifest(package, third_party_notices=good_notices, purpose="external")
            with self.assertRaisesRegex(static_release.ReleaseError, "external distribution is not enabled"):
                static_release._manifest(package)
            manifest = json.loads((package / "release.json").read_text())
            manifest.pop("purpose", None)
            (package / "release.json").write_text(json.dumps(manifest))
            (package / LEAFLET_PATH).write_text("tampered")
            with self.assertRaisesRegex(static_release.ReleaseError, "hash mismatch"):
                static_release._manifest(package)

    def test_legacy_format_requires_exact_historical_notice_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy = make_package(root, "legacy-tourist", "safe", notice_style="legacy")
            static_release._manifest(legacy)
            admin = make_package(root, "legacy-admin", "safe", app="admin")
            static_release._manifest(admin)
            missing_notice = make_package(root, "legacy-missing", "safe")
            with self.assertRaisesRegex(static_release.ReleaseError, "requires exactly one Leaflet notice"):
                static_release._manifest(missing_notice)
            extra_record = make_package(root, "legacy-extra", "safe", notice_style="legacy")
            manifest = json.loads((extra_record / "release.json").read_text())
            manifest["third_party_notices"][0]["extra"] = "not-historical"
            (extra_record / "release.json").write_text(json.dumps(manifest))
            with self.assertRaisesRegex(static_release.ReleaseError, "exact \\{name, license, path\\}"):
                static_release._manifest(extra_record)
            admin_with_notice = make_package(root, "legacy-admin-notice", "safe",
                                             notice_style="legacy", app="admin")
            with self.assertRaisesRegex(static_release.ReleaseError, "legacy third-party notice"):
                static_release._manifest(admin_with_notice)

    def test_legacy_tourist_leaflet_private_current_upgrade_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            backend = root / "backend.json"
            backend.write_text(json.dumps({"image_digest": "sha256:" + "a" * 64,
                                           "source_sha": "abcdef0123456789", "schema_head": "x", "capabilities": []}))
            source = root / "packages"
            source.mkdir()
            legacy = make_package(source, "legacy", "legacy", notice_style="legacy")
            new = make_new_format_package(source, "new", "tourist")
            web = root / "web"
            static_release.publish(web, legacy, backend, "tourist", root / "lock")
            self.assertEqual((web / "current" / "index.html").read_text(), "legacy")
            self.assertEqual(static_release._manifest(web / "current")["third_party_notices"][0]["path"], LEAFLET_PATH)
            static_release.publish(web, new, backend, "tourist", root / "lock")
            self.assertIn("new-format", (web / "current" / "index.html").read_text())
            self.assertEqual((web / "previous" / "index.html").read_text(), "legacy")
            static_release.rollback(web, "legacy", backend, "tourist", root / "lock")
            current = web / "current"
            self.assertEqual((current / "index.html").read_text(), "legacy")
            manifest = static_release._manifest(current)
            self.assertTrue(manifest["release_id"].startswith("rollback-"))
            self.assertEqual(manifest.get("purpose", "private"), "private")
            self.assertEqual(manifest["third_party_notices"][0]["path"], LEAFLET_PATH)
            self.assertEqual((current / LEAFLET_PATH).read_bytes(), LEAFLET_LICENSE.read_bytes())
            self.assertIn("new-format", (web / "previous" / "index.html").read_text())

    def test_external_package_publish_and_rollback_are_rejected_without_artifacts_or_switch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            backend = root / "backend.json"
            backend.write_text(json.dumps({"image_digest": "sha256:" + "a" * 64,
                                           "source_sha": "abcdef0123456789", "schema_head": "x", "capabilities": []}))
            source = root / "packages"
            source.mkdir()
            private = make_package(source, "private", "private", notice_style="legacy")
            external = make_package(source, "external", "external", notice_style="legacy")
            update_manifest(external, purpose="external")
            web = root / "web"
            static_release.publish(web, private, backend, "tourist", root / "lock")
            current_before = (web / "current").resolve()
            releases_before = sorted(p.name for p in (web / "releases").iterdir())
            with self.assertRaisesRegex(static_release.ReleaseError, "external distribution is not enabled"):
                static_release.publish(web, external, backend, "tourist", root / "lock")
            self.assertEqual((web / "current").resolve(), current_before)
            self.assertEqual(sorted(p.name for p in (web / "releases").iterdir()), releases_before)
            self.assertFalse((web / "releases/external").exists())
            shutil.copytree(external, web / "releases/external")
            update_manifest(web / "releases/external", release_id="external")
            releases_before = sorted(p.name for p in (web / "releases").iterdir())
            with self.assertRaisesRegex(static_release.ReleaseError, "external distribution is not enabled"):
                static_release.rollback(web, "external", backend, "tourist", root / "lock")
            self.assertEqual((web / "current").resolve(), current_before)
            self.assertEqual(sorted(p.name for p in (web / "releases").iterdir()), releases_before)
            self.assertFalse(any(name.startswith("rollback-") for name in releases_before))

    def test_publish_and_rollback_do_not_merge_legacy_assets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            backend = root / "backend.json"
            backend.write_text(json.dumps({"image_digest": "sha256:" + "a" * 64,
                                           "source_sha": "abcdef0123456789", "schema_head": "x", "capabilities": []}))
            source = root / "packages"
            source.mkdir()
            first = make_package(source, "first", "first", notice_style="legacy")
            second = make_package(source, "second", "second", notice_style="legacy")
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
