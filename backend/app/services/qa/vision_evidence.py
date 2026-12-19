from __future__ import annotations

import logging
from dataclasses import dataclass, replace

from app.schemas.chat import VisionConfirmation, VisionContext
from app.schemas.selection import SelectionContext
from app.services.qa.guided_selector import ResolvedInteraction
from app.services.rag.base import RetrievalScope


logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class VisionEvidenceResolution:
    resolved: ResolvedInteraction
    confirmed_title: str | None = None
    error_code: str | None = None
    error_message: str | None = None


async def resolve_vision_evidence(
    vision: VisionContext | None,
    resolved: ResolvedInteraction,
    *,
    vision_catalog,
    vision_site_id: str | None,
) -> VisionEvidenceResolution:
    """Bind a confirmed image to one current published attraction atomically.

    A visual confirmation is a visitor selection, so it must update the selection,
    retrieval scope, active subject, and catalog revision together. An explicit
    attraction named in the current query keeps priority over the image; when the
    query and the image disagree, the image must not silently redirect the answer.
    """
    if vision is None:
        return VisionEvidenceResolution(resolved=resolved)

    confirmation = vision.confirmation
    if confirmation is None:
        if resolved.resolution_source == "query":
            # A query that names its own attraction is already authoritative.
            return VisionEvidenceResolution(resolved=resolved)
        return VisionEvidenceResolution(
            resolved=replace(
                resolved,
                scope=None,
                active_subject=None,
                warnings=(*resolved.warnings, "vision_scope_unconfirmed"),
            )
        )

    selected_spot = await _find_confirmed_spot(
        confirmation,
        vision_catalog=vision_catalog,
        vision_site_id=vision_site_id,
    )
    entry_id = _published_entry_id(selected_spot)
    title = getattr(selected_spot, "title", "")

    if resolved.resolution_source == "query":
        # The current query is explicit input; never let a stale or different
        # visual confirmation replace it or inject an unrelated subject.
        if entry_id is not None and resolved.selection.attraction_id == entry_id:
            return VisionEvidenceResolution(resolved=resolved, confirmed_title=title)
        return VisionEvidenceResolution(resolved=resolved)

    if entry_id is None:
        return VisionEvidenceResolution(
            resolved=replace(resolved, scope=None, active_subject=None),
            error_code="vision_confirmation_stale",
            error_message="景点已下架、更新或不属于当前景区，请重新选择。",
        )

    return VisionEvidenceResolution(
        resolved=replace(
            resolved,
            selection=_selection_for_confirmed_spot(resolved.selection, entry_id),
            scope=RetrievalScope(source_entry_id=entry_id),
            resolution_source="selection",
            active_subject=title,
        ),
        confirmed_title=title,
    )


async def _find_confirmed_spot(
    confirmation: VisionConfirmation,
    *,
    vision_catalog,
    vision_site_id: str | None,
):
    """Return only the current published catalog entry the visitor confirmed."""
    if (
        vision_catalog is None
        or not vision_site_id
        or confirmation.site_id != vision_site_id
    ):
        return None

    try:
        catalog = await vision_catalog.list_for_site(vision_site_id)
        return next(
            (
                item
                for item in catalog.entries
                if item.site_id == vision_site_id
                and item.spot_code == confirmation.spot_code
                and item.published_revision_id == confirmation.published_revision_id
            ),
            None,
        )
    except Exception:
        logger.exception("Confirmed visual attraction catalog lookup failed")
        return None


def _published_entry_id(selected_spot) -> int | None:
    """Validate the catalog identifier before it can become a retrieval scope."""
    if selected_spot is None:
        return None
    entry_id = getattr(selected_spot, "entry_id", None)
    title = getattr(selected_spot, "title", "")
    if (
        not isinstance(entry_id, str)
        or not entry_id.isascii()
        or not entry_id.isdigit()
    ):
        return None
    parsed = int(entry_id)
    if parsed < 1 or not isinstance(title, str) or not title.strip():
        return None
    return parsed


def _selection_for_confirmed_spot(
    selection: SelectionContext,
    entry_id: int,
) -> SelectionContext:
    """Move the visitor selection to the confirmed attraction in the same update."""
    return selection.model_copy(
        update={
            "mode": "attraction",
            "attraction_id": entry_id,
            "route_id": None,
        }
    )
