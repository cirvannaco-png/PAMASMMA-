"""Governed social-content generation with a deterministic no-key fallback."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.config import get_settings


@dataclass(frozen=True)
class ContentBrief:
    brand: str
    topic: str
    audience: str
    objective: str
    platform: str
    tone: str
    call_to_action: str
    key_points: str = ""


def build_template_post(brief: ContentBrief) -> str:
    """Produce an editable, transparent template when no generative model is configured."""
    brand = brief.brand.strip()
    topic = brief.topic.strip()
    audience = brief.audience.strip()
    objective = brief.objective.strip()
    cta = brief.call_to_action.strip()
    points = brief.key_points.strip()

    opening = {
        "awareness": f"A better way to think about {topic.lower()} starts here.",
        "engagement": f"Let's talk about {topic.lower()}.",
        "leads": f"Looking for a smarter way to approach {topic.lower()}?",
        "sales": f"Ready to take the next step with {topic.lower()}?",
        "community": f"The best ideas grow when we share them. Here's one about {topic.lower()}.",
    }.get(objective.lower(), f"Here's something worth knowing about {topic.lower()}.")

    paragraphs = [opening]
    if brand:
        paragraphs.append(f"At {brand}, we believe useful ideas should lead to meaningful action.")
    if points:
        paragraphs.append(points)
    if audience:
        paragraphs.append(f"Created with {audience} in mind.")
    if cta:
        paragraphs.append(cta)
    brand_tag = re.sub(r"[^A-Za-z0-9]", "", brand) or "Ideas"
    paragraphs.append(f"#{brand_tag} #Growth #Community")
    return "\n\n".join(paragraphs)


def generation_mode() -> str:
    """Expose whether a real model or the no-key template is active."""
    return (
        "template_fallback"
        if get_settings().model_provider.lower() == "kernel"
        else "cognitive_model"
    )
