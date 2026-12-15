"""Offline package attestation primitives; not an authenticated review workflow.

The caller must obtain reviewer keys and their active status from a trusted
server-side registry. Never accept that registry from the package author.
HMAC provides shared-secret authentication, not non-repudiation or an audit log.
"""
from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from typing import Mapping

from pydantic import BaseModel, ConfigDict, Field

from app.services.knowledge.guide_package_gate import GuidePackage


class PackageAttestation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    reviewer_id: str = Field(min_length=1, max_length=100)
    key_id: str = Field(min_length=1, max_length=100)
    signature: str = Field(pattern=r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class ReviewerKey:
    reviewer_id: str
    secret: bytes
    active: bool
    # Explicit server-managed exact package IDs; empty means no authorization.
    authorized_packages: frozenset[str] = frozenset()


def _message(package: GuidePackage, reviewer_id: str, key_id: str) -> bytes:
    payload = {
        "domain": "guide-package-attestation-v1",
        "reviewer_id": reviewer_id,
        "key_id": key_id,
        "package": package.model_dump(mode="json"),
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def package_digest(package: GuidePackage) -> str:
    """Digest exact package state for comparison with an independent pointer."""
    payload = {"domain": "guide-package-current-v1", "package": package.model_dump(mode="json")}
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def sign_package(package: GuidePackage, *, reviewer_id: str, key_id: str, secret: bytes) -> PackageAttestation:
    """Sign an exact package; this alone does not authorize the signer."""
    if not reviewer_id.strip() or not key_id.strip() or len(secret) < 32:
        raise ValueError("reviewer, key id and a secret of at least 32 bytes are required")
    signature = hmac.new(secret, _message(package, reviewer_id, key_id), hashlib.sha256).hexdigest()
    return PackageAttestation(reviewer_id=reviewer_id, key_id=key_id, signature=signature)


def verify_package_attestation(
    package: GuidePackage, attestation: PackageAttestation, *, trusted_keys: Mapping[str, ReviewerKey]
) -> bool:
    """Fail closed unless the active reviewer key is authorized for this package."""
    key = trusted_keys.get(attestation.key_id)
    if (key is None or not key.active or key.reviewer_id != attestation.reviewer_id
            or len(key.secret) < 32 or package.package_id not in key.authorized_packages):
        return False
    # Reusing a secret across identities allows either holder to forge the
    # other's attestation. Include inactive keys: their holders may retain the
    # secret. This only detects duplicates visible in this supplied registry.
    if any(
        other.reviewer_id != key.reviewer_id and hmac.compare_digest(other.secret, key.secret)
        for other in trusted_keys.values()
    ):
        return False
    expected = hmac.new(
        key.secret, _message(package, attestation.reviewer_id, attestation.key_id), hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, attestation.signature)
