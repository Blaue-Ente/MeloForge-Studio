"""A short note for the clip director, written by a text model from the song's own lyrics."""

from __future__ import annotations

import re
from typing import Literal

Kind = Literal["lyrics", "atelier"]
Mode = Literal["stills", "mixed", "video"]

FOCUS = {
    ("lyrics", "stills"): "background pictures for a lyrics video: places, light, colours and mood",
    ("atelier", "stills"): "still pictures for the clip: places and key moments, light and mood",
    ("atelier", "mixed"): "scenes for the clip: places, characters, what happens and how the camera moves",
    ("atelier", "video"): "scenes for the clip: places, characters, what happens and how the camera moves",
}

_LABEL = re.compile(r"^\s*(бележк[аи]|бележки към режисьора|note|notes|director'?s note)\s*:\s*", re.IGNORECASE)
_QUOTES = "\"'„“”«»"


def director_note_messages(*, lyrics: str, title: str, genre: str, mood: str, kind: Kind, mode: Mode) -> list[dict[str, str]]:
    focus = FOCUS.get((kind, mode)) or FOCUS[("atelier", "stills") if kind == "atelier" else ("lyrics", "stills")]
    system = (
        "You help a music-video director. From the song below write a short brief describing "
        f"{focus}. Answer in Bulgarian, 1-3 short sentences, at most 400 characters. "
        "Concrete images, no rhymes, no quotes from the lyrics, no explanations, no markdown."
    )
    text = (lyrics or "").strip()
    if text == "[Instrumental]":
        text = ""
    user = f"Title: {title or 'none'}\nGenre: {genre or 'any'}\nMood: {mood or 'any'}\n"
    user += f"Lyrics:\n{text[:3000]}" if text else "The song is instrumental; go by the title, genre and mood."
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def clean_note(text: str, limit: int = 400) -> str:
    """Strip markdown, labels and wrapping quotes; cut at the last sentence end within `limit`."""
    note = re.sub(r"[*_#`]+", "", text or "").strip()
    note = _LABEL.sub("", note).strip().strip(_QUOTES).strip()
    note = re.sub(r"\s+", " ", note)
    if len(note) <= limit:
        return note
    cut = note[:limit]
    end = max(cut.rfind(mark) for mark in ".!?")
    return cut[: end + 1] if end > 0 else cut.rstrip() + "…"
