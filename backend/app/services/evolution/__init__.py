"""Dynamic-Evolution RAG services.

The package keeps historical runtime-policy compatibility separate from
knowledge facts. New candidate approval, release and rollback are disabled.
"""

from app.services.evolution.service import DynamicEvolutionService

__all__ = ["DynamicEvolutionService"]
