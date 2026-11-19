from __future__ import annotations

from collections.abc import Iterable

from planmytravel.ai.research.sources import source_id_for_url

_MAX_CONTENT_PER_ITEM = 500


def _clip(text: str, limit: int) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1].rstrip() + "…"


def _evidence_sort_key(item: object) -> tuple[float, float]:
    ver = str(getattr(item, "verification", "") or "")
    ver_score = 1.0 if ver == "verified" else (0.5 if ver == "estimated" else 0.0)
    conf = getattr(item, "confidence", None)
    conf_score = float(conf) if isinstance(conf, (int, float)) else 0.0
    return (ver_score, conf_score)


def format_findings(
    evidence: Iterable[object],
    *,
    max_chars: int,
) -> str:
    """Render persisted evidence as bounded, source-linked text for synthesis.

    Every block carries the deterministic source id so the model can reference
    only ids that exist in the retrieved source list.
    """
    grouped: dict[str, list[object]] = {}
    for item in evidence:
        section = str(getattr(item, "section", "general") or "general")
        grouped.setdefault(section, []).append(item)

    for items in grouped.values():
        items.sort(key=_evidence_sort_key, reverse=True)

    num_sections = max(1, len(grouped))
    per_section_budget = max(350, max_chars // num_sections)

    blocks: list[str] = []
    remaining = max_chars
    for section, items in grouped.items():
        heading = f"## {section}"
        if remaining <= len(heading) + 2:
            break
        section_lines = [heading]
        used = len(heading)
        section_cap = min(remaining, per_section_budget)
        for item in items:
            if used >= section_cap:
                break
            url = str(getattr(item, "url", "") or "")
            source_id = source_id_for_url(url) if url else "unknown"
            title = " ".join(str(getattr(item, "title", "") or "").split()) or url
            source_type = str(getattr(item, "source_type", "") or "other")
            confidence = getattr(item, "confidence", None)
            verification = str(getattr(item, "verification", "") or "unverified")
            metadata = f"Type: {source_type}; verification: {verification}"
            if isinstance(confidence, (int, float)):
                metadata += f"; confidence: {float(confidence):.2f}"
            header = f"[{source_id}] {title}\nURL: {url}\n{metadata}"
            budget = min(remaining - used - 2, section_cap - used - 2)
            if budget <= len(header) + 2:
                break
            raw_content = str(getattr(item, "content", "") or "")
            content_space = max(0, min(_MAX_CONTENT_PER_ITEM, budget - len(header) - 12))
            content = _clip(raw_content, content_space) if raw_content and content_space else ""
            block = header + (f"\nContent: {content}" if content else "")
            section_lines.append(block)
            used += len(block) + 2

        if len(section_lines) > 1:
            rendered = "\n\n".join(section_lines)
            blocks.append(rendered)
            remaining -= len(rendered) + 2
            if remaining <= 0:
                break

    text = "\n\n".join(blocks)
    return text[:max_chars]


__all__ = ["format_findings"]
