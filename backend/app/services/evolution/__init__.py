"""Dynamic-Evolution RAG services.

The package keeps runtime policy changes separate from knowledge facts.  A
candidate can change retrieval behaviour, but it cannot create or publish a
knowledge revision by itself.
"""

from app.services.evolution.service import DynamicEvolutionService

__all__ = ["DynamicEvolutionService"]
