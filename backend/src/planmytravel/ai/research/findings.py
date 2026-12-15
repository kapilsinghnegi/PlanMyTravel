from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

from planmytravel.ai.research.sources import source_id_for_url

_SOURCE_ID_RE = re.compile(r"\[(s[a-f0-9]+)\]")

_MAX_CONTENT_PER_ITEM = 280
_LOW_SIGNAL_HOSTS = (
    "instagram.com",
    "facebook.com",
    "tiktok.com",
    "pinterest.com",
    "youtube.com",
    "youtu.be",
)
_SECTION_PRIORITY = {
    "attractions": 0,
    "day_trips": 1,
    "accommodation": 2,
    "flights": 3,
    "trains": 4,
    "transfers": 5,
    "costs": 6,
    "transportation": 7,
    "restaurants": 8,
    "local_experiences": 9,
    "overview": 10,
    "practical": 11,
}


def _clip(text: str, limit: int) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1].rstrip() + "…"


def _evidence_sort_key(item: object) -> tuple[int, float, float]:
    url = str(getattr(item, "url", "") or "").lower()
    is_low_signal = 0 if any(host in url for host in _LOW_SIGNAL_HOSTS) else 1
    ver = str(getattr(item, "verification", "") or "")
    ver_score = 1.0 if ver == "verified" else (0.5 if ver == "estimated" else 0.0)
    conf = getattr(item, "confidence", None)
    conf_score = float(conf) if isinstance(conf, (int, float)) else 0.0
    return (is_low_signal, ver_score, conf_score)


def format_findings(
    evidence: Iterable[object],
    *,
    max_chars: int,
) -> str:
    """Render persisted evidence as bounded, source-linked text for synthesis.

    Every block carries the deterministic source id so the model can reference
    only ids that exist in the retrieved source list, with balanced per-section
    allocation across all retrieved sections.
    """
    grouped: dict[str, list[object]] = {}
    for item in evidence:
        section = str(getattr(item, "section", "general") or "general")
        grouped.setdefault(section, []).append(item)

    for items in grouped.values():
        items.sort(key=_evidence_sort_key, reverse=True)

    ordered_sections = sorted(
        grouped.items(),
        key=lambda pair: (_SECTION_PRIORITY.get(pair[0], 99), pair[0]),
    )
    num_sections = max(1, len(ordered_sections))
    section_weights: dict[str, float] = {
        "attractions": 2.0,
        "accommodation": 1.5,
        "transportation": 1.3,
        "flights": 1.2,
        "costs": 1.2,
        "overview": 1.1,
        "local_experiences": 1.1,
    }
    total_weight = sum(section_weights.get(sec, 0.85) for sec, _ in ordered_sections) or 1.0

    blocks: list[str] = []
    remaining = max_chars
    for idx, (section, items) in enumerate(ordered_sections):
        heading = f"## {section}"
        if remaining <= len(heading) + 4:
            break
        remaining_sections = max(1, num_sections - idx)
        weight_share = int(max_chars * (section_weights.get(section, 0.85) / total_weight))
        per_section_budget = max(120, weight_share)
        dynamic_cap = max(per_section_budget, remaining // remaining_sections)
        section_cap = min(remaining, dynamic_cap)
        section_lines = [heading]
        used = len(heading)
        for item in items:
            if used >= section_cap:
                break
            url = str(getattr(item, "url", "") or "")
            source_id = source_id_for_url(url) if url else "unknown"
            title = _clip(str(getattr(item, "title", "") or url), 55)
            header = f"[{source_id}] {title} ({url})"
            budget = min(remaining - used - 2, section_cap - used - 2)
            if budget <= len(header) + 2:
                break
            raw_content = str(getattr(item, "content", "") or "")
            content_space = max(0, min(_MAX_CONTENT_PER_ITEM, budget - len(header) - 4))
            content = (
                _clip(raw_content, content_space) if raw_content and content_space >= 24 else ""
            )
            block = f"{header}: {content}" if content else header
            section_lines.append(block)
            used += len(block) + 2

        if len(section_lines) > 1:
            rendered = "\n".join(section_lines)
            blocks.append(rendered)
            remaining -= len(rendered) + 2
            if remaining <= 0:
                break

    text = "\n\n".join(blocks)
    return text[:max_chars]


def select_relevant_sources_for_findings[SourceT](
    sources: Sequence[SourceT],
    findings: str,
    *,
    max_sources: int = 24,
) -> list[SourceT]:
    """Filter sources to those cited in ``findings``, preserving fallback attribution."""
    findings_source_ids = set(_SOURCE_ID_RE.findall(findings))
    relevant = [
        src
        for src in sources
        if not findings_source_ids or getattr(src, "id", None) in findings_source_ids
    ][:max_sources]
    if not relevant:
        return list(sources[:max_sources])
    return relevant


__all__ = ["format_findings", "select_relevant_sources_for_findings"]
