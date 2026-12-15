from datetime import datetime, timezone

import pytest

from app.services.knowledge.guide_package_attestation import ReviewerKey, sign_package, verify_package_attestation
from app.services.knowledge.guide_package_gate import (
    EvidenceConflict, FactBinding, GuidePackage, Review, ReviewedFact, binding_digest,
)


def test_attestation_binds_reviewer_package_and_conflicts_and_respects_revocation():
    binding = FactBinding(fact_id="f1", claim="示例", entry_id=1, revision_id="r1",
                          chunk_id="c1", source_ref="来源", evidence_quote="原文")
    review = Review(reviewer="reviewer-1", reviewed_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                    decision="approved", binding_sha256=binding_digest(binding))
    package = GuidePackage(package_id="pilot", facts=[ReviewedFact(binding=binding, review=review)],
                           unresolved_conflicts=[EvidenceConflict(fact_id="f1", description="存在冲突")])
    secret = b"a" * 32
    signed = sign_package(package, reviewer_id="reviewer-1", key_id="key-1", secret=secret)
    keys = {"key-1": ReviewerKey(reviewer_id="reviewer-1", secret=secret, active=True,
                                 authorized_packages=frozenset({"pilot"}))}
    assert verify_package_attestation(package, signed, trusted_keys=keys)
    assert not verify_package_attestation(package.model_copy(update={"unresolved_conflicts": []}), signed, trusted_keys=keys)
    assert not verify_package_attestation(package.model_copy(update={"package_id": "other"}), signed, trusted_keys=keys)
    assert not verify_package_attestation(package, signed, trusted_keys={})
    assert not verify_package_attestation(package, signed, trusted_keys={"key-1": ReviewerKey("reviewer-1", secret, False, frozenset({"pilot"}))})
    assert not verify_package_attestation(package, signed, trusted_keys={"key-1": ReviewerKey("other", secret, True, frozenset({"pilot"}))})
    assert not verify_package_attestation(package, signed, trusted_keys={"key-1": ReviewerKey("reviewer-1", b"b" * 32, True, frozenset({"pilot"}))})
    assert not verify_package_attestation(package, signed, trusted_keys={"key-1": ReviewerKey("reviewer-1", secret, True)})
    assert not verify_package_attestation(package, signed, trusted_keys={"key-1": ReviewerKey("reviewer-1", secret, True, frozenset({"other"}))})
    for active in (True, False):
        duplicated = {**keys, "key-2": ReviewerKey("reviewer-2", secret, active, frozenset({"pilot"}))}
        assert not verify_package_attestation(package, signed, trusted_keys=duplicated)
    # Multiple key IDs for the same identity are not cross-identity impersonation.
    same_identity = {**keys, "key-2": ReviewerKey("reviewer-1", secret, False)}
    assert verify_package_attestation(package, signed, trusted_keys=same_identity)
    assert not verify_package_attestation(package, signed.model_copy(update={"signature": "0" * 64}), trusted_keys=keys)
    with pytest.raises(ValueError):
        sign_package(package, reviewer_id="reviewer-1", key_id="key-1", secret=b"weak")
