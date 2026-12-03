import pytest
from pydantic import ValidationError

from app.schemas import LyricsDraftRequest, SongRequest, TrendRequest
from app.services import trends
from app.services.lyrics import LANGUAGE_NAMES, lyrics_writer_messages, whisper_language
from app.services.trends import GENRES


def _user(**kwargs) -> str:
    base = {"prompt": "p", "genre": "pop", "mood": "", "language": "bg", "duration_seconds": 90}
    return lyrics_writer_messages(**{**base, **kwargs})[1]["content"]


@pytest.mark.parametrize("code", ["bg", "en", "sr", "hr", "el", "ro", "tr"])
def test_song_requests_accept_balkan_languages(code):
    assert SongRequest(prompt="ppp", language=code).language == code
    assert LyricsDraftRequest(prompt="ppp", language=code, duet=True, duet_language=code).duet_language == code
    assert TrendRequest(genre="pop", language=code).language == code
    assert code in LANGUAGE_NAMES


def test_unsupported_language_is_rejected():
    with pytest.raises(ValidationError):
        SongRequest(prompt="ppp", language="mk")
    with pytest.raises(ValidationError):
        LyricsDraftRequest(prompt="ppp", duet_language="sq")


def test_bilingual_duet_gives_each_voice_its_language_and_keeps_the_chorus_in_the_song_language():
    text = _user(duet=True, duet_language="sr")
    assert "male voice sings in Bulgarian" in text
    assert "female voice sings in Serbian" in text
    assert "chorus together in Bulgarian" in text
    assert "[Verse 2 - female, Serbian]" in text
    assert "Language: Bulgarian" in text


def test_same_language_or_no_duet_has_no_bilingual_instruction():
    assert "female voice sings in" not in _user(duet=True, duet_language="bg")
    assert "female voice sings in" not in _user(duet=False, duet_language="sr")
    assert "female voice sings in" not in _user(duet=True)


def test_serbian_lyrics_are_written_in_latin_script():
    assert "Latin script" in _user(language="sr")
    assert "Latin script" in _user(duet=True, duet_language="sr")
    assert "Latin script" not in _user(language="hr", duet=True, duet_language="el")


def test_whisper_detects_the_language_only_for_a_bilingual_duet():
    assert whisper_language({"language": "bg", "duet": True, "duet_language": "sr"}) == ""
    assert whisper_language({"language": "bg", "duet": True, "duet_language": "bg"}) == "bg"
    assert whisper_language({"language": "el", "duet": False, "duet_language": "sr"}) == "el"
    assert whisper_language({"language": "ro"}) == "ro"
    assert whisper_language({}) == "bg"


def test_trend_summary_uses_the_requested_language_name():
    content = trends.analysis_messages(GENRES["pop"], [], {}, "el")[1]["content"]
    assert "Requested language for themes/summary: Greek" in content
