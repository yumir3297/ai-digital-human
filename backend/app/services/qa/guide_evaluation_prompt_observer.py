"""Opt-in, in-memory prompt observation for controlled evaluations only."""
from __future__ import annotations

import hashlib

from app.services.llm.prompt_builder import select_evidence_documents
from app.services.qa.guide_evaluation_snapshot import EvidenceSnapshot


class EvaluationPromptObserver:
    """Wrap the actual provider's builder; do not share across concurrent runs.

    Captures evidence rendered at build time, not network delivery or model
    behavior. No queries, memory, prompt messages or credentials are stored.
    """
    def __init__(self, builder, snapshots: list[EvidenceSnapshot]):
        self.builder = builder
        self.max_documents = builder.max_documents
        self.snapshots = {(s.reference.entry_id, s.reference.revision_id, s.reference.chunk_id): s for s in snapshots}
        self.observations: list[dict] = []

    def build(self, query, documents, **kwargs):
        prompt = self.builder.build(query, documents, **kwargs)
        selected = select_evidence_documents(documents, self.max_documents)
        items = []
        for document, evidence in zip(selected, prompt.evidence, strict=True):
            snapshot = self.snapshots.get((document.entry_id, document.revision_id, document.chunk_id))
            if snapshot is None:
                status = "reference_not_in_snapshot"
            elif evidence.source != snapshot.source:
                status = "source_mismatch"
            elif evidence.title != snapshot.title:
                status = "title_mismatch"
            elif not evidence.content.strip():
                status = "empty_content"
            elif evidence.content not in snapshot.content:
                status = "content_mismatch"
            else:
                status = "rendered_content_matches"
            items.append({"evidence_id": evidence.evidence_id, "entry_id": document.entry_id,
                          "revision_id": document.revision_id, "chunk_id": document.chunk_id,
                          "content_sha256": hashlib.sha256(evidence.content.encode("utf-8")).hexdigest(),
                          "rendered_chars": len(evidence.content), "status": status})
        self.observations.append({"prompt_version": prompt.version, "evidence": items,
                                  "provider_delivery_verified": False})
        return prompt
