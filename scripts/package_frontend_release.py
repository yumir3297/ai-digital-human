#!/usr/bin/env python3
"""Package one built app with a strict, file-hashed release manifest."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tempfile


NOTICE_MAP_REL = "scripts/third_party_notice_sources.json"


def _load_notice_evidence() -> tuple[dict, Path, str]:
    evidence_path = ROOT / NOTICE_MAP_REL
    try:
        evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("third-party notice source map is missing or invalid") from exc
    lock_sha = file_sha256(LOCK_PATH)
    if evidence.get("format") != 2 or evidence.get("lock_sha256") != lock_sha:
        raise ValueError("third-party notice source map is not bound to the current lock file")
    if not all(isinstance(evidence.get(key), dict)
               for key in ("packages", "generated_runtime", "embedded_runtime")):
        raise ValueError("third-party notice source map is incomplete")
    return evidence, evidence_path, lock_sha


def emitted_packages(app: str, dist: Path) -> tuple[list[dict], dict]:
    """Resolve Rollup's output-chunk module inventory against the exact lock."""
    lock = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
    packages = lock.get("packages", {})
    lock_keys = sorted((key for key in packages if key.startswith("node_modules/")),
                       key=len, reverse=True)
    inventory_path = dist / ".vite/module-inventory.json"
    try:
        inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("production output module inventory is missing or invalid") from exc
    if not isinstance(inventory, dict):
        raise ValueError("unsupported production module inventory")
    if inventory.get("format") != 1 or not isinstance(inventory.get("chunks"), list):
        raise ValueError("unsupported production module inventory")
    if not inventory["chunks"]:
        raise ValueError("production module inventory has no chunks")
    artifact_hashes = {}
    used: set[str] = set()
    virtual_modules: set[str] = set()
    for chunk in inventory["chunks"]:
        if not isinstance(chunk, dict):
            raise ValueError("invalid chunk record in production module inventory")
        file_name, sources = chunk.get("file"), chunk.get("modules")
        if not isinstance(file_name, str) or not isinstance(sources, list) or not sources:
            raise ValueError("invalid or empty chunk record in production module inventory")
        if file_name in artifact_hashes:
            raise ValueError(f"duplicate chunk record in production module inventory: {file_name}")
        artifact = (dist / file_name).resolve()
        if not artifact.is_relative_to(dist.resolve()) or not artifact.is_file():
            raise ValueError(f"inventory chunk is missing or unsafe: {file_name}")
        artifact_hashes[file_name] = file_sha256(artifact)
        for source in sources:
            if not isinstance(source, str):
                raise ValueError("invalid module source in production module inventory")
            normalized = source.replace("\\", "/").split("?", 1)[0]
            if normalized.startswith("\0") or normalized.startswith("virtual:"):
                virtual_modules.add(normalized.removeprefix("\0").removeprefix("virtual:"))
                continue
            matched = None
            for key in lock_keys:
                if (normalized == key or normalized.startswith(key + "/") or
                        normalized.endswith("/" + key) or ("/" + key + "/") in normalized):
                    matched = key
                    break
            if matched is not None:
                used.add(matched)
                continue
            if "node_modules/" in normalized:
                match = re.search(r"(?:^|/)node_modules/((?:@[^/]+/)?[^/]+)(?:/|$)", normalized)
                if match:
                    raise ValueError(f"emitted dependency is absent from package lock: {match.group(1)}")
    assets_dir = dist / "assets"
    built_chunks = ({p.relative_to(dist).as_posix() for p in assets_dir.rglob("*.js") if p.is_file()}
                    if assets_dir.is_dir() else set())
    if not built_chunks:
        raise ValueError("built app has no JavaScript assets for module inventory verification")
    if set(artifact_hashes) != built_chunks:
        raise ValueError("production module inventory does not cover every built JavaScript chunk")
    evidence, _, _ = _load_notice_evidence()
    expected_runtime = {lock_path for lock_path, spec in evidence["packages"].items()
                        if app in spec.get("apps", [])}
    missing_runtime = sorted(expected_runtime - used)
    if missing_runtime:
        raise ValueError("production module inventory is missing expected runtime package(s): " +
                         ", ".join(missing_runtime))
    unexpected_runtime = sorted(used - expected_runtime)
    if unexpected_runtime:
        raise ValueError("production module inventory contains unexpected runtime package(s) for app: " +
                         ", ".join(unexpected_runtime))
    for lock_path, spec in evidence["generated_runtime"].items():
        if app not in spec.get("apps", []):
            continue
        markers = spec.get("virtual_markers") or []
        if not any(any(marker in virtual for marker in markers) for virtual in virtual_modules):
            raise ValueError("production module inventory is missing expected generated runtime markers: " +
                             str(spec.get("name", lock_path)))
    result = []
    for key in sorted(used):
        name = re.split(r"(?:^|/)node_modules/", key)[-1]
        info = packages[key]
        package_dir = NODE_MODULES.joinpath(*key.removeprefix("node_modules/").split("/"))
        package_json = json.loads((package_dir / "package.json").read_text(encoding="utf-8"))
        if package_json.get("version") != info.get("version"):
            raise ValueError(f"installed package does not match lock version: {name}")
        result.append({"name": name, "version": info.get("version", "unknown"), "lock_path": key,
                       "installed_name": package_json.get("name"),
                       "license_declared": info.get("license")})
    css_files = [p.relative_to(dist).as_posix() for p in dist.rglob("*.css")]
    return result, {
        "method": "private Rollup chunk inventory; module source identifiers normalized relative to frontend root/node_modules without absolute machine paths",
        "chunks": artifact_hashes,
        "virtual_modules": sorted(virtual_modules),
        "unresolved": [
            {"scope": "css-and-static-assets", "files": css_files,
             "reason": "Rollup inventory does not attribute CSS/static assets to exact package source; app-specific known CSS bases are documented in evidence.notice_basis.app_notes, and full attribution remains pending"}
        ] if css_files or any(p.is_file() for p in dist.rglob("*")) else [],
    }


def _repo_relative_file(raw: object) -> Path:
    if not isinstance(raw, str) or not raw:
        raise ValueError("trusted notice source path is missing")
    rel = PurePosixPath(raw)
    if rel.is_absolute() or any(part in ("", ".", "..") for part in rel.parts):
        raise ValueError(f"trusted notice source must be repository-relative: {raw}")
    source = ROOT.joinpath(*rel.parts).resolve()
    if not source.is_relative_to(ROOT.resolve()):
        raise ValueError(f"trusted notice source escapes repository: {raw}")
    if not source.is_file():
        raise ValueError(f"trusted notice source missing or changed: {raw}")
    return source


def _copy_notice_material(material: object, stage: Path, notice_dir: Path,
                          used_names: set[str]) -> dict:
    if not isinstance(material, dict):
        raise ValueError("trusted notice material record is invalid")
    source_name = material.get("source")
    filename = material.get("filename")
    expected = material.get("sha256")
    if not isinstance(filename, str) or not filename or any(ch in filename for ch in ("/", "\\")):
        raise ValueError("trusted notice filename is invalid")
    if filename in (".", "..") or filename in used_names:
        raise ValueError(f"duplicate or unsafe trusted notice filename: {filename}")
    if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("trusted notice source hash is invalid")
    source = _repo_relative_file(source_name)
    if file_sha256(source) != expected:
        raise ValueError(f"trusted notice source missing or changed: {source_name}")
    destination = notice_dir / filename
    destination.write_bytes(source.read_bytes())
    used_names.add(filename)
    return {"path": destination.relative_to(stage).as_posix(),
            "sha256": file_sha256(destination),
            "source": source_name, "source_sha256": expected}


def _installed_identity(lock_path: str, version: str, expected_installed_name: str,
                        display_name: str) -> str:
    package_dir = NODE_MODULES.joinpath(*lock_path.removeprefix("node_modules/").split("/"))
    try:
        package_json = json.loads((package_dir / "package.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"installed package metadata is unavailable: {display_name}") from exc
    if package_json.get("version") != version:
        raise ValueError(f"installed package does not match lock version: {display_name}")
    if package_json.get("name") != expected_installed_name:
        raise ValueError(
            f"installed package alias mismatch for {display_name}: expected {expected_installed_name}, "
            f"found {package_json.get('name')}")
    return expected_installed_name


def stage_notices(app: str, stage: Path, dependencies: list[dict],
                  provenance: dict | None = None) -> tuple[list[dict], list[dict]]:
    notice_dir = stage / "licenses"
    notice_dir.mkdir(exist_ok=True)
    evidence, _, lock_sha = _load_notice_evidence()
    lock_data = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
    package_specs = evidence["packages"]
    generated_specs = evidence["generated_runtime"]
    embedded_specs = evidence["embedded_runtime"]
    expected_runtime_paths = {lock_path for lock_path, spec in package_specs.items()
                              if app in spec.get("apps", [])}
    actual_runtime_paths = {dependency["lock_path"] for dependency in dependencies}
    missing_runtime = sorted(expected_runtime_paths - actual_runtime_paths)
    if missing_runtime:
        raise ValueError("notice staging is missing expected runtime package(s): " +
                         ", ".join(missing_runtime))
    complete, pending = [], []
    used_names: set[str] = set()
    selected_lock_paths: set[str] = set()

    def append_record(record: dict, spec: dict) -> None:
        reason = spec.get("license_review_pending") or spec.get("license_status")
        if reason:
            if isinstance(reason, list):
                reason = "; ".join(str(item) for item in reason)
            record["license_review_pending"] = reason
            pending.append({"name": record["name"], "version": record["version"],
                            "lock_path": record.get("lock_path"), "reason": reason})
        complete.append(record)

    def build_record(name: str, version: str, lock_path: str, installed_name: str,
                     license_declared: object, spec: dict) -> dict:
        materials = spec.get("materials")
        if not isinstance(materials, list) or not materials:
            raise ValueError(f"trusted notice material list is empty: {name}")
        copied = [_copy_notice_material(material, stage, notice_dir, used_names)
                  for material in materials]
        record = {
            "name": name,
            "version": version,
            "lock_path": lock_path,
            "installed_name": installed_name,
            "license_declared": license_declared or spec.get("license_declared"),
            "source_kind": spec.get("source_kind", "runtime-package"),
            "materials": copied,
        }
        if isinstance(spec.get("notice_basis"), list):
            record["notice_basis"] = list(spec["notice_basis"])
        return record

    for dependency in dependencies:
        lock_path, name, version = dependency["lock_path"], dependency["name"], dependency["version"]
        spec = package_specs.get(lock_path) or generated_specs.get(lock_path)
        if spec is None:
            raise ValueError(f"runtime dependency has no version-bound material map: {name}")
        if spec.get("version") != version:
            raise ValueError(f"trusted notice mapping version does not match lock: {name}")
        if app not in spec.get("apps", []):
            raise ValueError(f"runtime dependency is not mapped for app {app}: {name}")
        expected_installed = spec.get("installed_name") or dependency.get("installed_name") or name
        installed_name = _installed_identity(lock_path, version, expected_installed, name)
        record = build_record(name, version, lock_path, installed_name,
                              dependency.get("license_declared"), spec)
        append_record(record, spec)
        selected_lock_paths.add(lock_path)

    virtual_modules = [str(item) for item in (provenance or {}).get("virtual_modules", [])]
    for lock_path, spec in generated_specs.items():
        if app not in spec.get("apps", []):
            continue
        markers = spec.get("virtual_markers") or []
        if not any(any(marker in virtual for marker in markers) for virtual in virtual_modules):
            raise ValueError("notice staging is missing expected generated runtime markers: " +
                             str(spec.get("name", lock_path)))
        if lock_path in selected_lock_paths:
            continue
        lock_entry = lock_data.get("packages", {}).get(lock_path, {})
        if lock_entry.get("version") != spec.get("version"):
            raise ValueError(f"generated runtime notice is not bound to lock: {spec.get('name')}")
        display_name = spec.get("name") or lock_path.removeprefix("node_modules/")
        expected_installed = spec.get("installed_name") or display_name
        installed_name = _installed_identity(lock_path, spec["version"], expected_installed,
                                             display_name)
        record = build_record(display_name, spec["version"], lock_path, installed_name,
                              spec.get("license_declared"), spec)
        append_record(record, spec)
        selected_lock_paths.add(lock_path)

    selected_trigger_paths = {dependency["lock_path"] for dependency in dependencies}
    for name, spec in embedded_specs.items():
        if app not in spec.get("apps", []):
            continue
        triggers = spec.get("trigger_lock_paths") or []
        if not any(trigger in selected_trigger_paths for trigger in triggers):
            continue
        materials = spec.get("materials")
        if not isinstance(materials, list) or not materials:
            raise ValueError(f"trusted embedded notice material list is empty: {name}")
        copied = [_copy_notice_material(material, stage, notice_dir, used_names)
                  for material in materials]
        record = {
            "name": spec.get("name", name),
            "version": spec.get("version"),
            "license_declared": spec.get("license_declared"),
            "source_kind": spec.get("source_kind", "embedded-runtime"),
            "carrier_lock_paths": list(triggers),
            "embedded_in": spec.get("embedded_in"),
            "materials": copied,
        }
        if isinstance(spec.get("notice_basis"), list):
            record["notice_basis"] = list(spec["notice_basis"])
        complete.append(record)

    return complete, pending


ROOT = Path(__file__).resolve().parents[1]
NODE_MODULES = ROOT / "frontend/node_modules"
LOCK_PATH = ROOT / "frontend/package-lock.json"
CAPABILITIES = {
    "tourist": ["visitor-config-v1", "chat-sse-v1", "tourist-feedback-v1", "guide-context-v1"],
    "admin": ["admin-runtime-limits-v1", "admin-auth-v1", "knowledge-import-v1"],
}
FORBIDDEN_SUFFIXES = {".vrm", ".vrma", ".glb", ".webp", ".mp3", ".ttf", ".png", ".map"}
FORBIDDEN_MARKERS = ("/models/", "/motions/", "/assets/slides/", "bg-scenic.png", "garden-wide", "garden-portrait", "garden-ambience", "guide-name-serif")


def validate_showcase_dist(app: str, dist: Path) -> None:
    manifest_path = dist / ".vite/manifest.json"
    if not manifest_path.is_file():
        raise ValueError("internal-mode build is not packageable")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("invalid Vite manifest")
    for item in manifest.values():
        for key in ("file", "css", "assets"):
            values = item.get(key, []) if isinstance(item, dict) else []
            values = [values] if isinstance(values, str) else values
            for value in values:
                if isinstance(value, str) and (value.lower().endswith(tuple(FORBIDDEN_SUFFIXES)) or any(marker in value.lower() for marker in FORBIDDEN_MARKERS)):
                    raise ValueError(f"unapproved asset in Vite manifest: {value}")
    for path in dist.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"symlinks are forbidden in showcase output: {path.relative_to(dist)}")
        if not path.is_file():
            continue
        rel = path.relative_to(dist).as_posix()
        if path.suffix.lower() in FORBIDDEN_SUFFIXES:
            raise ValueError(f"unapproved asset extension in showcase output: {rel}")
        if any(marker in rel.lower() for marker in FORBIDDEN_MARKERS):
            raise ValueError(f"unapproved asset path in showcase output: {rel}")
        if path.suffix.lower() in {".js", ".css", ".html", ".json"}:
            text = path.read_text(encoding="utf-8", errors="ignore").lower()
            if any(marker in text for marker in FORBIDDEN_MARKERS):
                raise ValueError(f"unapproved asset reference in showcase output: {rel}")
            if path.suffix.lower() in {".js", ".css"} and "sourcemappingurl" in text:
                raise ValueError(f"source map reference is forbidden in showcase output: {rel}")
            if app == "tourist" and "autonavi.com/appmaptile" in text:
                raise ValueError("unlicensed online map tile endpoint in tourist bundle")


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def package(app: str, release_id: str, dist: Path, output: Path, source_sha: str | None = None, purpose: str = "private") -> Path:
    if purpose == "external":
        raise ValueError("external distribution is not enabled; no release artifact was created")
    if purpose != "private":
        raise ValueError("release purpose must be private or external")
    if app not in CAPABILITIES or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", release_id):
        raise ValueError("app must be tourist/admin and release id must be safe")
    dist, output = dist.resolve(), output.resolve()
    frontend_dist = (ROOT / "frontend/dist").resolve()
    fixtures = (ROOT / "scripts/tests/fixtures").resolve()
    if output == dist or output.is_relative_to(dist) or dist.is_relative_to(output):
        raise ValueError("release output and input dist must be separate, non-overlapping directories")
    if output == frontend_dist or output.is_relative_to(frontend_dist):
        raise ValueError("release output must not be placed inside the protected frontend/dist tree")
    if output == fixtures or output.is_relative_to(fixtures):
        if not output.is_relative_to(fixtures / app):
            raise ValueError("release output must not touch another site's isolated fixture root")
    if not (dist == (frontend_dist / app).resolve() or dist.is_relative_to(fixtures / app)):
        raise ValueError("dist path must match the selected app output or isolated private contract fixture")
    if not (dist / "index.html").is_file():
        raise ValueError("built app directory must contain index.html")
    validate_showcase_dist(app, dist)
    dependencies, provenance = emitted_packages(app, dist)
    if any(path.is_symlink() for path in dist.rglob("*")):
        raise ValueError("dist contains symlinks")
    unexpected = {p.relative_to(dist).as_posix() for p in dist.rglob("*") if p.is_file()}
    if any(name.startswith(".public-") or "internal-manifest" in name for name in unexpected):
        raise ValueError("dist contains internal or staging artifacts")
    if output.exists():
        raise ValueError("release output must not already exist")
    if source_sha is None:
        status = subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True)
        if status.strip():
            raise ValueError("source worktree must be clean to derive its release SHA")
        source_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    if not re.fullmatch(r"[0-9a-fA-F]{7,64}", source_sha):
        raise ValueError("source SHA must be a full or abbreviated git SHA")
    lock_data = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
    vite_version = lock_data.get("packages", {}).get("node_modules/vite", {}).get("version")
    if not vite_version:
        raise ValueError("package lock does not contain a resolved Vite version")
    evidence, evidence_path, lock_sha = _load_notice_evidence()
    stage_parent = output.parent
    stage_parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".release-stage-", dir=stage_parent))
    try:
        shutil.copytree(dist, stage, dirs_exist_ok=True)
        notices, pending = stage_notices(app, stage, dependencies, provenance)
        files = {
            path.relative_to(stage).as_posix(): file_sha256(path)
            for path in sorted(stage.rglob("*")) if path.is_file()
        }
        notice_basis = {
            "app_notes": list(evidence.get("supplemental_basis", {}).get(app, [])),
            "runtime_packages": [
                {"name": item["name"], "version": item["version"],
                 "lock_path": item["lock_path"], "installed_name": item.get("installed_name")}
                for item in notices if item.get("source_kind") == "runtime-package"
            ],
            "generated_runtime": [
                {"name": item["name"], "version": item["version"],
                 "lock_path": item["lock_path"], "installed_name": item.get("installed_name")}
                for item in notices if item.get("source_kind") == "generated-runtime"
            ],
            "embedded_runtime": [
                {"name": item["name"], "version": item["version"],
                 "carrier_lock_paths": item.get("carrier_lock_paths", []),
                 "embedded_in": item.get("embedded_in")}
                for item in notices if item.get("source_kind") == "embedded-runtime"
            ],
        }
        manifest = {
            "format": 1, "app": app, "release_id": release_id, "source_sha": source_sha,
            "build_mode": "licensed-showcase",
            "purpose": purpose,
            "showcase_verified": True,
            "build_tool": {"name": "Vite", "version": vite_version},
            "evidence": {"lock_sha256": lock_sha,
                         "materials_manifest": "scripts/third_party_notice_sources.json",
                         "materials_manifest_sha256": file_sha256(evidence_path),
                         "notice_basis": notice_basis},
            "production_dependencies": dependencies,
            "provenance": provenance,
            "third_party_notices": notices,
            "license_review_pending": pending,
            "required_backend_capabilities": CAPABILITIES[app], "files": files,
        }
        (stage / "release.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        stage.rename(output)
    except Exception:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", choices=tuple(CAPABILITIES), required=True)
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--dist", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-sha")
    parser.add_argument("--purpose", choices=("private", "external"), default="private", help="external is disabled; this CLI only packages private trusted deployments")
    args = parser.parse_args()
    try:
        result = package(args.app, args.release_id, args.dist, args.output, args.source_sha, args.purpose)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(2, f"release packaging failed: {exc}\n")
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
