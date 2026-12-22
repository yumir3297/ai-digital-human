#!/usr/bin/env python3
"""Publish and roll back isolated tourist/admin static releases atomically."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
import fcntl

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from check_release_compatibility import CompatibilityError, check_frontend_release  # noqa: E402

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
FORBIDDEN_SUFFIXES = {".vrm", ".vrma", ".glb", ".webp", ".mp3", ".ttf", ".png", ".map"}
FORBIDDEN_MARKERS = ("/models/", "/motions/", "/assets/slides/", "bg-scenic.png", "garden-wide", "garden-portrait", "garden-ambience", "guide-name-serif")
LEGACY_LEAFLET_PATH = "licenses/Leaflet-BSD-2-Clause.txt"
LEGACY_LEAFLET_SHA256 = "53e8dc25862014e4324741ca18fbe3611e11d42ef69f59f86ea8c5389647d4cb"
NOTICE_MAP_REL = "scripts/third_party_notice_sources.json"
NEW_RELEASE_KEYS = ("evidence", "production_dependencies", "provenance", "license_review_pending")


class ReleaseError(ValueError):
    pass


@contextmanager
def _deployment_lock(web: Path, lock_file: Path | None):
    lock_path = Path(lock_file) if lock_file else web.parent / ".deploy.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ReleaseError(f"another release/deployment operation holds {lock_path}") from exc
        yield
    finally:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        finally:
            os.close(descriptor)


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_file(root: Path, name: str) -> Path:
    rel = PurePosixPath(name)
    if rel.is_absolute() or not rel.parts or any(part in ("", ".", "..") for part in rel.parts):
        raise ReleaseError(f"unsafe release path: {name}")
    path = root.joinpath(*rel.parts)
    if not path.resolve().is_relative_to(root.resolve()):
        raise ReleaseError(f"release path escapes root: {name}")
    return path


def _is_new_format(data: dict) -> bool:
    if any(key in data for key in NEW_RELEASE_KEYS) or "purpose" in data:
        return True
    files = data.get("files")
    return isinstance(files, dict) and ".vite/module-inventory.json" in files


def _validate_legacy_release(directory: Path, data: dict) -> None:
    notices = data.get("third_party_notices", [])
    if not isinstance(notices, list):
        raise ReleaseError("legacy third-party notice records must be a list")
    if data["app"] == "admin":
        if notices:
            raise ReleaseError("legacy admin release requires empty third_party_notices")
        return
    if len(notices) != 1 or not isinstance(notices[0], dict):
        raise ReleaseError("legacy tourist release requires exactly one Leaflet notice record")
    notice = notices[0]
    if set(notice.keys()) != {"name", "license", "path"}:
        raise ReleaseError("legacy tourist notice must be the exact {name, license, path} record")
    if notice.get("name") != "Leaflet" or notice.get("license") != "BSD-2-Clause":
        raise ReleaseError("legacy tourist notice must be the verified Leaflet BSD-2-Clause record")
    if notice.get("path") != LEGACY_LEAFLET_PATH:
        raise ReleaseError("legacy Leaflet notice path is not the verified historical path")
    notice_path = _safe_file(directory, LEGACY_LEAFLET_PATH)
    if not notice_path.is_file() or _file_sha256(notice_path) != LEGACY_LEAFLET_SHA256:
        raise ReleaseError("third-party notice missing or hash mismatch: Leaflet")


def _load_notice_material_map() -> tuple[dict, Path, str, dict]:
    map_path = ROOT / NOTICE_MAP_REL
    lock_path = ROOT / "frontend/package-lock.json"
    try:
        evidence = json.loads(map_path.read_text(encoding="utf-8"))
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReleaseError("trusted notice material map or lock is unavailable") from exc
    if (evidence.get("format") != 2 or
            not all(isinstance(evidence.get(key), dict)
                    for key in ("packages", "generated_runtime", "embedded_runtime"))):
        raise ReleaseError("trusted notice material map is invalid")
    lock_sha = _file_sha256(lock_path)
    if evidence.get("lock_sha256") != lock_sha:
        raise ReleaseError("trusted notice material map is not bound to the fixed lock")
    return evidence, map_path, lock_sha, lock


def _expected_new_format_notices(app: str, evidence: dict) -> list[dict]:
    packages = evidence["packages"]
    generated = evidence["generated_runtime"]
    embedded = evidence["embedded_runtime"]
    expected = []
    runtime_paths = set()

    def material_map(spec: dict, label: str) -> dict:
        materials = spec.get("materials")
        if not isinstance(materials, list) or not materials:
            raise ReleaseError(f"trusted notice material map is incomplete: {label}")
        result = {}
        for material in materials:
            if not isinstance(material, dict):
                raise ReleaseError(f"trusted notice material map is invalid: {label}")
            filename = material.get("filename")
            digest = material.get("sha256")
            if (not isinstance(filename, str) or not filename or any(ch in filename for ch in ("/", "\\"))
                    or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
                raise ReleaseError(f"trusted notice material map is invalid: {label}")
            result[f"licenses/{filename}"] = digest
        return result

    for lock_path, spec in sorted(packages.items()):
        if app not in spec.get("apps", []):
            continue
        runtime_paths.add(lock_path)
        name = re.split(r"(?:^|/)node_modules/", lock_path)[-1]
        expected.append({
            "name": name, "version": spec.get("version"),
            "materials": material_map(spec, lock_path),
            "pending": bool(spec.get("license_review_pending") or spec.get("license_status")),
        })
    for lock_path, spec in sorted(generated.items()):
        if app not in spec.get("apps", []):
            continue
        expected.append({
            "name": spec.get("name") or lock_path.removeprefix("node_modules/"),
            "version": spec.get("version"),
            "materials": material_map(spec, lock_path),
            "pending": bool(spec.get("license_review_pending") or spec.get("license_status")),
        })
    for name, spec in sorted(embedded.items()):
        if app not in spec.get("apps", []):
            continue
        triggers = spec.get("trigger_lock_paths") or []
        if not any(trigger in runtime_paths for trigger in triggers):
            continue
        expected.append({
            "name": spec.get("name", name), "version": spec.get("version"),
            "materials": material_map(spec, name),
            "pending": bool(spec.get("license_review_pending") or spec.get("license_status")),
        })
    return expected


def _validate_new_format_release(directory: Path, data: dict, files: dict[str, str]) -> None:
    evidence, map_path, lock_sha, lock = _load_notice_material_map()
    release_evidence = data.get("evidence")
    if not isinstance(release_evidence, dict):
        raise ReleaseError("new-format release is missing release evidence")
    if release_evidence.get("lock_sha256") != lock_sha:
        raise ReleaseError("new-format release evidence does not match the fixed lock")
    if release_evidence.get("materials_manifest") != NOTICE_MAP_REL:
        raise ReleaseError("new-format release evidence does not name the material map")
    if release_evidence.get("materials_manifest_sha256") != _file_sha256(map_path):
        raise ReleaseError("new-format release evidence does not match the trusted material map")
    app = data["app"]
    expected_runtime = {lock_path: spec for lock_path, spec in evidence["packages"].items()
                        if app in spec.get("apps", [])}
    dependencies = data.get("production_dependencies")
    if not isinstance(dependencies, list) or not dependencies:
        raise ReleaseError("new-format release has no production dependency inventory")
    seen_dependencies = set()
    for dependency in dependencies:
        if not isinstance(dependency, dict):
            raise ReleaseError("new-format release dependency record is invalid")
        lock_path = dependency.get("lock_path")
        name = dependency.get("name")
        version = dependency.get("version")
        installed_name = dependency.get("installed_name")
        if not all(isinstance(value, str) and value
                   for value in (lock_path, name, version, installed_name)):
            raise ReleaseError("new-format release dependency record is incomplete")
        if lock_path in seen_dependencies:
            raise ReleaseError(f"new-format release has duplicate dependency: {lock_path}")
        spec = expected_runtime.get(lock_path)
        if spec is None:
            raise ReleaseError(f"new-format release has unexpected production dependency: {lock_path}")
        expected_name = re.split(r"(?:^|/)node_modules/", lock_path)[-1]
        expected_installed = spec.get("installed_name") or expected_name
        if (name != expected_name or version != spec.get("version") or
                installed_name != expected_installed):
            raise ReleaseError(f"new-format release dependency does not match fixed lock: {lock_path}")
        lock_version = lock.get("packages", {}).get(lock_path, {}).get("version")
        if lock_version != version:
            raise ReleaseError(f"new-format release dependency does not match fixed lock: {lock_path}")
        seen_dependencies.add(lock_path)
    if seen_dependencies != set(expected_runtime):
        missing = sorted(set(expected_runtime) - seen_dependencies)
        raise ReleaseError("new-format release is missing expected runtime dependencies: " + ", ".join(missing))

    provenance = data.get("provenance")
    if not isinstance(provenance, dict):
        raise ReleaseError("new-format release is missing provenance")
    chunks = provenance.get("chunks")
    if not isinstance(chunks, dict) or not chunks:
        raise ReleaseError("new-format release has no emitted chunk provenance")
    for chunk_name, digest in chunks.items():
        if (not isinstance(chunk_name, str) or not isinstance(digest, str) or
                not re.fullmatch(r"[0-9a-f]{64}", digest)):
            raise ReleaseError("new-format release chunk provenance is invalid")
        if files.get(chunk_name) != digest:
            raise ReleaseError(f"new-format release chunk provenance does not match file: {chunk_name}")
        path = _safe_file(directory, chunk_name)
        if not path.is_file() or _file_sha256(path) != digest:
            raise ReleaseError(f"new-format release chunk provenance hash mismatch: {chunk_name}")
    packaged_chunks = {name for name in files if name.startswith("assets/") and name.endswith(".js")}
    if not packaged_chunks or set(chunks) != packaged_chunks:
        raise ReleaseError("new-format release chunk provenance does not cover packaged JavaScript assets")
    virtual_modules = provenance.get("virtual_modules")
    if not isinstance(virtual_modules, list) or not all(isinstance(item, str) for item in virtual_modules):
        raise ReleaseError("new-format release virtual runtime provenance is invalid")
    if not isinstance(provenance.get("unresolved"), list):
        raise ReleaseError("new-format release provenance is incomplete")
    for lock_path, spec in evidence["generated_runtime"].items():
        if app not in spec.get("apps", []):
            continue
        markers = spec.get("virtual_markers") or []
        if not any(any(marker in virtual for marker in markers) for virtual in virtual_modules):
            raise ReleaseError("new-format release is missing expected generated runtime markers: " +
                               str(spec.get("name", lock_path)))

    notices = data.get("third_party_notices")
    if not isinstance(notices, list) or not notices:
        raise ReleaseError("new-format release is missing third-party notice records")
    by_identity = {}
    for notice in notices:
        name = notice.get("name")
        version = notice.get("version")
        if not isinstance(name, str) or not name:
            raise ReleaseError("new-format release notice name is invalid")
        if not isinstance(version, str) or not version:
            raise ReleaseError(f"new-format release notice version is invalid: {name}")
        key = (name, version)
        if key in by_identity:
            raise ReleaseError(f"new-format release has duplicate notice record: {key[0]}")
        by_identity[key] = notice
    expected_notices = _expected_new_format_notices(app, evidence)
    for expected in expected_notices:
        notice = by_identity.get((expected["name"], expected["version"]))
        if notice is None:
            raise ReleaseError(f"new-format release is missing required third-party notice: {expected['name']}")
        actual_materials = {}
        for material in notice.get("materials", []):
            if isinstance(material, dict) and isinstance(material.get("path"), str) and isinstance(material.get("sha256"), str):
                actual_materials[material["path"]] = material["sha256"]
        for material_path, digest in expected["materials"].items():
            if actual_materials.get(material_path) != digest:
                raise ReleaseError(f"new-format release notice material missing or altered: {expected['name']} {material_path}")
            if files.get(material_path) != digest:
                raise ReleaseError(f"new-format release notice material file missing or altered: {material_path}")
            material_file = _safe_file(directory, material_path)
            if not material_file.is_file() or _file_sha256(material_file) != digest:
                raise ReleaseError(f"new-format release notice material hash mismatch: {material_path}")
        if expected["pending"] and not notice.get("license_review_pending"):
            raise ReleaseError(f"new-format release is missing pending license marker: {expected['name']}")
    pending = data.get("license_review_pending")
    if not isinstance(pending, list) or not all(isinstance(item, dict) for item in pending):
        raise ReleaseError("new-format release license_review_pending is invalid")
    pending_names = set()
    for item in pending:
        pending_name = item.get("name")
        if not isinstance(pending_name, str) or not pending_name:
            raise ReleaseError("new-format release pending license name is invalid")
        pending_names.add(pending_name)
    expected_pending = {item["name"] for item in expected_notices if item["pending"]}
    if not expected_pending <= pending_names:
        raise ReleaseError("new-format release is missing required pending license entries: " +
                           ", ".join(sorted(expected_pending - pending_names)))


def _manifest(directory: Path) -> dict:
    try:
        data = json.loads((directory / "release.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReleaseError(f"invalid release manifest in {directory}") from exc
    if not isinstance(data, dict) or data.get("app") not in ("tourist", "admin") or not ID_RE.fullmatch(str(data.get("release_id", ""))):
        raise ReleaseError("release manifest requires app and safe release_id")
    if data.get("build_mode") != "licensed-showcase":
        raise ReleaseError("only a licensed-showcase package may be published or rolled back")
    purpose = data.get("purpose", "private")
    if purpose not in ("private", "external"):
        raise ReleaseError("release purpose is invalid")
    if purpose == "external":
        raise ReleaseError("external distribution is not enabled; publish and rollback are private-only")
    if data.get("showcase_verified") is not True:
        raise ReleaseError("only a verified licensed-showcase package may be published or rolled back")
    notices = data.get("third_party_notices", [])
    if not isinstance(notices, list):
        raise ReleaseError("third-party notice records must be a list")
    for notice in notices:
        if not isinstance(notice, dict):
            raise ReleaseError("third-party notice record is incomplete")
        name = notice.get("name")
        if not isinstance(name, str) or not name:
            raise ReleaseError("third-party notice record is incomplete")
        materials = notice.get("materials")
        legacy_leaflet = False
        if materials is None:
            # Pre-materials private tourist packages carried only {name, license, path}.
            if (name != "Leaflet" or data.get("app") != "tourist" or
                    notice.get("license") != "BSD-2-Clause"):
                raise ReleaseError("legacy third-party notice record is only accepted for private tourist Leaflet BSD-2-Clause")
            if notice.get("path") != LEGACY_LEAFLET_PATH:
                raise ReleaseError("legacy Leaflet notice path is not the verified historical path")
            digest = notice.get("sha256", LEGACY_LEAFLET_SHA256)
            if digest != LEGACY_LEAFLET_SHA256:
                raise ReleaseError("legacy Leaflet notice digest differs from verified historical bytes")
            materials = [{"path": LEGACY_LEAFLET_PATH, "sha256": LEGACY_LEAFLET_SHA256}]
            legacy_leaflet = True
        if not isinstance(materials, list) or not materials:
            raise ReleaseError("third-party notice record is incomplete")
        for material in materials:
            if not isinstance(material, dict):
                raise ReleaseError("third-party notice material is incomplete")
            rel, digest = material.get("path"), material.get("sha256")
            if not isinstance(rel, str) or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ReleaseError("third-party notice material is incomplete")
            if name == "Leaflet" and (rel != LEGACY_LEAFLET_PATH or digest != LEGACY_LEAFLET_SHA256):
                raise ReleaseError("Leaflet notice path or digest differs from verified historical bytes")
            notice_path = _safe_file(directory, rel)
            if not notice_path.is_file() or _file_sha256(notice_path) != digest:
                raise ReleaseError(f"third-party notice missing or hash mismatch: {name}")
            if legacy_leaflet and rel != LEGACY_LEAFLET_PATH:
                raise ReleaseError("legacy Leaflet notice path is not the verified historical path")
    if not (directory / ".vite/manifest.json").is_file():
        raise ReleaseError("showcase package is missing its production Vite manifest")
    files = data.get("files")
    if not isinstance(files, dict) or "index.html" not in files:
        raise ReleaseError("release manifest requires index.html and file hashes")
    for name, digest in files.items():
        if not isinstance(name, str) or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ReleaseError("release file map contains invalid entry")
        path = _safe_file(directory, name)
        if not path.is_file() or _file_sha256(path) != digest:
            raise ReleaseError(f"release file missing or hash mismatch: {name}")
        if path.suffix.lower() in FORBIDDEN_SUFFIXES or any(marker in name.lower() for marker in FORBIDDEN_MARKERS):
            raise ReleaseError(f"unapproved showcase asset: {name}")
        if path.suffix.lower() in {".js", ".css", ".html", ".json"}:
            content = path.read_text(encoding="utf-8", errors="ignore").lower()
            if any(marker in content for marker in FORBIDDEN_MARKERS):
                raise ReleaseError(f"unapproved showcase asset reference: {name}")
            if path.suffix.lower() in {".js", ".css"} and "sourcemappingurl" in content:
                raise ReleaseError(f"source map reference is forbidden: {name}")
            if data["app"] == "tourist" and "autonavi.com/appmaptile" in content:
                raise ReleaseError("unlicensed online map tile endpoint in tourist package")
    actual = {p.relative_to(directory).as_posix() for p in directory.rglob("*") if p.is_file() and p.relative_to(directory).as_posix() != "release.json"}
    if actual != set(files):
        raise ReleaseError("release contains unmanifested or missing files")
    if _is_new_format(data):
        _validate_new_format_release(directory, data, files)
    else:
        _validate_legacy_release(directory, data)
    return data


def _current(web: Path) -> Path | None:
    link = web / "current"
    if not link.exists() and not link.is_symlink():
        return None
    if not link.is_symlink():
        raise ReleaseError("legacy current directory detected; migrate it out-of-band after backup, then retry (automatic in-place migration is disabled)")
    resolved = link.resolve(strict=True)
    if not resolved.is_relative_to((web / "releases").resolve()):
        raise ReleaseError("current points outside this site's releases directory")
    _manifest(resolved)
    return resolved


def _copy_tree(source: Path, target: Path) -> None:
    for name in _manifest(source)["files"]:
        src = _safe_file(source, name)
        dst = _safe_file(target, name)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            if _file_sha256(dst) != _file_sha256(src):
                raise ReleaseError(f"asset filename collision with different content: {name}")
        else:
            shutil.copyfile(src, dst)


def _make_static_tree_readable(root: Path) -> None:
    """Static releases are public assets; make their tree traversable/readable by NGINX."""
    for path in root.rglob("*"):
        if path.is_dir():
            os.chmod(path, 0o755)
        elif path.is_file():
            os.chmod(path, 0o644)
    os.chmod(root, 0o755)


def _snapshot(web: Path, base: Path, extra: Path | None, release_id: str) -> Path:
    releases = web / "releases"
    web.mkdir(parents=True, exist_ok=True)
    os.chmod(web, 0o755)
    releases.mkdir(parents=True, exist_ok=True)
    if releases.is_symlink():
        raise ReleaseError("releases directory must not be a symlink")
    os.chmod(releases, 0o755)
    target = releases / release_id
    if target.exists():
        raise ReleaseError(f"release already exists: {release_id}")
    stage = Path(tempfile.mkdtemp(prefix=".stage-", dir=releases))
    try:
        base_manifest = _manifest(base)
        if extra:
            raise ReleaseError("legacy asset merging is disabled for licensed showcase releases")
        _copy_tree(base, stage)
        manifest = dict(base_manifest)
        manifest["release_id"] = release_id
        manifest["files"] = {
            str(path.relative_to(stage).as_posix()): _file_sha256(path)
            for path in sorted(stage.rglob("*")) if path.is_file() and path.name != "release.json"
        }
        (stage / "release.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        _manifest(stage)
        _make_static_tree_readable(stage)
        os.replace(stage, target)
        return target
    except Exception:
        shutil.rmtree(stage, ignore_errors=True)
        raise


def _switch(web: Path, target: Path, old: Path | None) -> Path:
    web.mkdir(parents=True, exist_ok=True)
    base = web.resolve()
    if old:
        _replace_symlink(web / "previous", os.path.relpath(old.resolve(), base))
    _replace_symlink(web / "current", os.path.relpath(target.resolve(), base))
    return target


def _replace_symlink(link: Path, destination: str) -> None:
    temp = link.with_name(f".{link.name}.{os.getpid()}.tmp")
    temp.unlink(missing_ok=True)
    os.symlink(destination, temp)
    os.replace(temp, link)


def publish(web_root: Path, release_dir: Path, backend_release: Path, app: str | None = None, lock_file: Path | None = None) -> Path:
    web, source = Path(web_root).absolute(), Path(release_dir).resolve()
    with _deployment_lock(web, lock_file):
        candidate = _manifest(source)
        if app is not None and (app not in ("tourist", "admin") or app != candidate["app"]):
            raise ReleaseError("explicit app must be tourist/admin and match release manifest")
        try:
            check_frontend_release(source / "release.json", Path(backend_release))
        except CompatibilityError as exc:
            raise ReleaseError(str(exc)) from exc
        old = _current(web)
        if old and _manifest(old)["app"] != candidate["app"]:
            raise ReleaseError("cross-app publish is forbidden")
        target = _snapshot(web, source, None, candidate["release_id"])
        return _switch(web, target, old)


def rollback(web_root: Path, release_id: str, backend_release: Path, app: str | None = None, lock_file: Path | None = None) -> Path:
    web = Path(web_root).absolute()
    with _deployment_lock(web, lock_file):
        return _rollback_locked(web, release_id, backend_release, app)


def _rollback_locked(web: Path, release_id: str, backend_release: Path, app: str | None) -> Path:
    if app is not None and app not in ("tourist", "admin"):
        raise ReleaseError("app must be tourist or admin")
    if not ID_RE.fullmatch(release_id):
        raise ReleaseError("unsafe release id")
    old = _current(web)
    target_release = (web / "releases" / release_id).resolve(strict=True)
    if not target_release.is_relative_to((web / "releases").resolve()):
        raise ReleaseError("rollback target outside this site's release directory")
    target_manifest = _manifest(target_release)
    if target_manifest["release_id"] != release_id:
        raise ReleaseError("rollback release id does not match manifest")
    if app is not None and target_manifest["app"] != app:
        raise ReleaseError("explicit app does not match rollback manifest")
    if old and _manifest(old)["app"] != target_manifest["app"]:
        raise ReleaseError("cross-app rollback is forbidden")
    try:
        check_frontend_release(target_release / "release.json", Path(backend_release))
    except CompatibilityError as exc:
        raise ReleaseError(str(exc)) from exc
    rollback_id = "rollback-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target = _snapshot(web, target_release, None, rollback_id)
    return _switch(web, target, old)


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("publish", "rollback"):
        item = sub.add_parser(command)
        item.add_argument("--web-root", type=Path, required=True)
        item.add_argument("--backend-release", type=Path, required=True)
        item.add_argument("--app", choices=("tourist", "admin"), required=True)
        item.add_argument("--lock-file", type=Path, required=True)
        if command == "publish":
            item.add_argument("--release-dir", type=Path, required=True)
        else:
            item.add_argument("--release-id", required=True)
    args = parser.parse_args()
    try:
        result = publish(args.web_root, args.release_dir, args.backend_release, args.app, args.lock_file) if args.command == "publish" else rollback(args.web_root, args.release_id, args.backend_release, args.app, args.lock_file)
    except (ReleaseError, OSError) as exc:
        parser.exit(2, f"release rejected: {exc}\n")
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
