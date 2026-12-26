"""Low-cost, deterministic compression for provider-bound conversation context.

This module deliberately performs no extra model call. It uses bounded,
extractive summarisation and exact-message deduplication so compression itself
does not create additional Gemini spend.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class CompressionStats:
    input_tokens_estimate: int
    output_tokens_estimate: int
    messages_before: int
    messages_after: int

    @property
    def estimated_tokens_saved(self) -> int:
        return max(0, self.input_tokens_estimate - self.output_tokens_estimate)


def estimate_tokens(text: str) -> int:
    """Conservative character-based estimate; provider usage remains authoritative."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def _extractive_summary(text: str, max_chars: int) -> str:
    """Keep high-signal original sentences; never invent or paraphrase facts."""
    if len(text) <= max_chars:
        return text
    if max_chars <= 80:
        return text[:max_chars]
    parts = [
        item.strip()
        for item in re.split(r"(?<=[.!?])\s+|\n+", text)
        if item.strip()
    ]
    if not parts:
        return text[:max_chars]
    scored: list[tuple[int, int, str]] = []
    for index, part in enumerate(parts):
        lower = part.casefold()
        score = 0
        score += 4 if re.search(r"\b(must|must not|never|always|required|constraint|decision|goal|target|deadline)\b", lower) else 0
        score += 2 if re.search(r"\d", part) else 0
        score += 2 if "http" in lower or "github.com" in lower else 0
        score += 1 if len(part) > 45 else 0
        score += 1 if index == 0 or index == len(parts) - 1 else 0
        scored.append((score, index, part))
    chosen: list[tuple[int, str]] = []
    used = 0
    for _, index, part in sorted(scored, key=lambda item: (-item[0], item[1])):
        cost = len(part) + (2 if chosen else 0)
        if used + cost <= max_chars:
            chosen.append((index, part))
            used += cost
    if not chosen:
        return text[:max_chars]
    summary = " … ".join(part for _, part in sorted(chosen))
    return summary[:max_chars]


def compress_provider_context(
    system_prompt: str,
    messages: list[dict],
    max_input_tokens: int = 12_000,
) -> tuple[str, list[dict], CompressionStats]:
    """Compress only conversation history while protecting the system prompt
    and the latest user request. Inputs are copied; caller-owned objects are
    never mutated.
    """
    safe_messages = [
        {"role": str(item.get("role", "user")), "content": str(item.get("content", ""))}
        for item in messages
        if isinstance(item, dict) and str(item.get("content", "")).strip()
    ]
    original_total = estimate_tokens(system_prompt) + sum(
        estimate_tokens(item["content"]) for item in safe_messages
    )
    if not safe_messages:
        stats = CompressionStats(original_total, estimate_tokens(system_prompt), 0, 0)
        return system_prompt, [], stats

    latest_user_index = next(
        (i for i in range(len(safe_messages) - 1, -1, -1) if safe_messages[i]["role"] == "user"),
        len(safe_messages) - 1,
    )
    latest_user = safe_messages[latest_user_index]
    prompt_tokens = estimate_tokens(system_prompt)
    # A system prompt is governance-bearing and is never silently truncated.
    available = max(256, max_input_tokens - prompt_tokens)
    current_tokens = estimate_tokens(latest_user["content"])
    if current_tokens >= available:
        latest_user = {
            "role": "user",
            "content": _extractive_summary(latest_user["content"], max(1024, available * 4)),
        }
        current_tokens = estimate_tokens(latest_user["content"])
    remaining = max(0, available - current_tokens)

    older = safe_messages[:latest_user_index]
    seen: set[tuple[str, str]] = set()
    deduplicated: list[dict] = []
    for item in older:
        key = (item["role"], _normalise(item["content"]))
        if key in seen:
            continue
        seen.add(key)
        deduplicated.append(item)

    # Retain recent history first. If it does not fit, collapse older turns
    # into a compact extractive note; no additional LLM call is made.
    kept_reversed: list[dict] = []
    for item in reversed(deduplicated):
        cost = estimate_tokens(item["content"])
        if cost <= remaining:
            kept_reversed.append(item)
            remaining -= cost
            continue
        if remaining >= 96:
            compact = _extractive_summary(item["content"], remaining * 4)
            compact_cost = estimate_tokens(compact)
            if compact.strip() and compact_cost <= remaining:
                kept_reversed.append({"role": item["role"], "content": compact})
                remaining -= compact_cost
        break

    output = list(reversed(kept_reversed)) + [latest_user]
    output_total = estimate_tokens(system_prompt) + sum(
        estimate_tokens(item["content"]) for item in output
    )
    stats = CompressionStats(
        input_tokens_estimate=original_total,
        output_tokens_estimate=output_total,
        messages_before=len(safe_messages),
        messages_after=len(output),
    )
    return system_prompt, output, stats
