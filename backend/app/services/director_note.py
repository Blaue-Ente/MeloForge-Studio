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


def _last_sentence_end(text: str) -> int:
    return max(text.rfind(mark) for mark in ".!?…")


def clean_note(text: str, limit: int = 400, truncated: bool = False) -> str:
    """Strip markdown, wrapping quotes and labels; keep it within `limit` characters.

    A note that runs over is cut at a sentence end in its second half, else at a word with "…".
    `truncated` (the model hit its token cap) drops the unfinished last sentence.
    """
    note = re.sub(r"\s+", " ", re.sub(r"[*_#`]+", "", text or "")).strip()
    # Quotes around the whole answer only: a quoted word at the start ("„Кръчма“ в нощта.") stays.
    if len(note) > 1 and note[0] in _QUOTES and note[-1] in _QUOTES:
        note = note[1:-1].strip()
    note = _LABEL.sub("", note).strip()
    if truncated:
        end = _last_sentence_end(note)
        if end > 0:
            note = note[: end + 1]
    if len(note) <= limit:
        return note
    cut = note[:limit]
    end = _last_sentence_end(cut)
    if end >= limit // 2:
        return cut[: end + 1]
    words = cut[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:—-")
    return words + "…"
