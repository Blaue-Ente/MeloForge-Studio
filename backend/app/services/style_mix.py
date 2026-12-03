"""Computed blend of two genre presets plus duet and choir tags for the ACE-Step caption.

Free and predictable: the same main style, second style and share always give the same caption.
"""

from __future__ import annotations

import re
from typing import Literal

from app.services.trends import GenrePreset

Choir = Literal["none", "backing", "chorus"]

DUET_TAG = "male and female duet vocals"
CHOIR_TAGS = {"backing": "choir backing vocals", "chorus": "choir in chorus"}


def vocal_tags(duet: bool, choir: Choir) -> list[str]:
    tags = [DUET_TAG] if duet else []
    if choir in CHOIR_TAGS:
        tags.append(CHOIR_TAGS[choir])
    return tags


_SINGLE_VOICE = re.compile(r"\bvocal$", re.IGNORECASE)  # "clear lead vocal", "passionate vocal"


def _tags(text: str) -> list[str]:
    return [part.strip() for part in text.split(",") if part.strip()]


def _without_voice(tags: list[str]) -> list[str]:
    return [tag for tag in tags if not _SINGLE_VOICE.search(tag)]


def blend_styles(main: GenrePreset, second: GenrePreset | None, share: float,
                 duet: bool = False, choir: Choir = "none") -> dict:
    """Caption, mood and BPM range for `main` with `share` (0.1–0.5) of `second` mixed in."""
    if second is not None and second.id == main.id:
        second = None
    share = min(0.5, max(0.1, share))
    # A duet replaces the preset's single lead voice; the second style never brings its own voice.
    tags = _without_voice(_tags(main.caption)) if duet else _tags(main.caption)
    mood = main.mood
    low, high = main.bpm
    if second is not None:
        second_tags = _without_voice(_tags(second.caption))
        tags += second_tags[: round(len(second_tags) * share * 2)]
        tags.append(f"{_tags(main.caption)[0]} with {second_tags[0]} influences")
        low = round(main.bpm[0] * (1 - share) + second.bpm[0] * share)
        high = round(main.bpm[1] * (1 - share) + second.bpm[1] * share)
        if share >= 0.3:
            mood = ", ".join(_tags(main.mood) + _tags(second.mood)[:1])
    voices = vocal_tags(duet, choir)
    seen: set[str] = set()
    caption = []
    for tag in tags + voices:
        if tag.lower() not in seen:
            seen.add(tag.lower())
            caption.append(tag)
    return {"caption": ", ".join(caption), "mood": mood, "bpm": [low, high], "vocal_tags": voices}
