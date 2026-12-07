"""Calcul de stats par job (partagé API + MCP).

Métriques de base + diversité inter-batch (Jaccard) + réutilisation des termes
renvoyés par les outils RAG (search_terms / random_term).
"""

from __future__ import annotations

import json
from typing import Any


def _norm_tag(tag: str) -> str:
    return tag.strip().lower().replace(" ", "_")


def _tag_set(prompt: str) -> set[str]:
    return {_norm_tag(t) for t in prompt.split(",") if t.strip()}


def _extract_tool_terms(tool_calls: list[dict]) -> set[str]:
    """Termes distincts renvoyés par les outils (search_terms/random_term)."""
    terms: set[str] = set()
    for tc in tool_calls or []:
        name = tc.get("name")
        raw = tc.get("result")
        if name == "search_terms":
            try:
                data = json.loads(raw)
                for item in data:
                    if isinstance(item, dict) and item.get("term"):
                        terms.add(_norm_tag(item["term"]))
            except (json.JSONDecodeError, TypeError):
                pass
        elif name == "random_term":
            try:
                data = json.loads(raw)
                if isinstance(data, list):
                    for t in data:
                        if isinstance(t, str):
                            terms.add(_norm_tag(t))
            except (json.JSONDecodeError, TypeError):
                pass
    return terms


def compute_job_stats(
    job_id: int,
    drafts: list[dict],
    images: list[dict],
) -> dict[str, Any]:
    """Stats de base + diversité + réutilisation des termes (CONTRATS §3-5)."""
    prompts = [p for d in drafts for p in d.get("prompts", [])]
    all_tags = [t for p in prompts for t in p.split(",") if t.strip()]

    # diversité entre batches consécutifs (Jaccard sur les ensembles de tags)
    batch_sets: list[set[str]] = []
    for d in drafts:
        s: set[str] = set()
        for p in d.get("prompts", []):
            s |= _tag_set(p)
        batch_sets.append(s)
    similarities: list[float] = []
    for i in range(1, len(batch_sets)):
        a, b = batch_sets[i - 1], batch_sets[i]
        union = a | b
        similarities.append(round(len(a & b) / len(union), 3) if union else 0.0)

    # réutilisation : termes renvoyés par les outils ∩ tags des prompts
    tool_terms: set[str] = set()
    for d in drafts:
        tool_terms |= _extract_tool_terms(d.get("tool_calls", []))
    prompt_terms: set[str] = set()
    for p in prompts:
        prompt_terms |= _tag_set(p)
    reused = tool_terms & prompt_terms

    images_done = sum(1 for i in images if i.get("status") == "done")
    images_failed = sum(1 for i in images if i.get("status") == "failed")
    avg_similarity = (
        round(sum(similarities) / len(similarities), 3) if similarities else None
    )

    return {
        "job_id": job_id,
        "draft_batches": len(drafts),
        "prompts": len(prompts),
        "tokens": sum((d.get("usage") or {}).get("tokens") or 0 for d in drafts),
        "duration_ms": sum((d.get("usage") or {}).get("duration_ms") or 0 for d in drafts),
        "tool_calls": sum(len(d.get("tool_calls", [])) for d in drafts),
        "avg_tags": round(len(all_tags) / len(prompts), 2) if prompts else 0,
        "diversity": {
            "batch_similarities": similarities,
            "max_similarity": max(similarities) if similarities else None,
            "avg_similarity": avg_similarity,
        },
        "tool_reuse": {
            "tool_terms": len(tool_terms),
            "reused_terms": len(reused),
            "reuse_rate": round(len(reused) / len(tool_terms), 3) if tool_terms else None,
        },
        "images": {
            "total": len(images),
            "done": images_done,
            "failed": images_failed,
        },
    }


def compute_theme_stats(drafts: list[dict]) -> list[dict[str, Any]]:
    """Agrégats par thème (CONTRATS §5) : prompts, tags, tool_calls, tokens, avg_tags."""
    agg: dict[str, dict[str, Any]] = {}
    for d in drafts:
        theme = d.get("theme") or "(sans thème)"
        a = agg.setdefault(theme, {"prompts": 0, "tags": 0, "tool_calls": 0, "tokens": 0})
        prompts = d.get("prompts", [])
        a["prompts"] += len(prompts)
        a["tags"] += sum(len([t for t in p.split(",") if t.strip()]) for p in prompts)
        a["tool_calls"] += len(d.get("tool_calls", []))
        a["tokens"] += (d.get("usage") or {}).get("tokens") or 0
    themes = []
    for theme, a in agg.items():
        avg_tags = round(a["tags"] / a["prompts"], 2) if a["prompts"] else 0
        themes.append({**a, "theme": theme, "avg_tags": avg_tags})
    themes.sort(key=lambda x: -x["prompts"])
    return themes
