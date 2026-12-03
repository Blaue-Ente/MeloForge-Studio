import asyncio

import pytest
from fastapi import HTTPException

from app import main
from app.schemas import StyleMixRequest
from app.services.style_mix import blend_styles, vocal_tags
from app.services.trends import GENRES


def test_no_second_style_keeps_main_caption():
    r = blend_styles(GENRES["pop"], None, 0.3)
    assert r["caption"] == GENRES["pop"].caption and r["mood"] == GENRES["pop"].mood and r["bpm"] == [95, 125]
    assert r["vocal_tags"] == []


def test_second_style_adds_tags_by_share():
    low = blend_styles(GENRES["balkan"], GENRES["synthwave"], 0.1)
    high = blend_styles(GENRES["balkan"], GENRES["synthwave"], 0.5)
    syn = [t.strip() for t in GENRES["synthwave"].caption.split(",")[1:]]
    assert low["caption"].startswith(GENRES["balkan"].caption)
    assert sum(t in low["caption"] for t in syn) <= 1  # round(5 * 0.1 * 2) = 1 tag, possibly the genre word itself
    assert all(t in high["caption"] for t in syn)
    assert high["caption"].endswith("balkan pop with synthwave influences")
    assert low["caption"].endswith("balkan pop with synthwave influences")


def test_bpm_and_mood_are_weighted():
    r = blend_styles(GENRES["balkan"], GENRES["synthwave"], 0.3)
    assert r["bpm"] == [95, 126]  # round(130 * .7 + 118 * .3 = 126.4)
    assert r["mood"] == "passionate, festive, nostalgic"
    assert blend_styles(GENRES["balkan"], GENRES["synthwave"], 0.2)["mood"] == "passionate, festive"


def test_same_second_style_is_ignored():
    assert blend_styles(GENRES["pop"], GENRES["pop"], 0.5) == blend_styles(GENRES["pop"], None, 0.5)


def test_vocal_tags_end_the_caption():
    r = blend_styles(GENRES["pop"], None, 0.3, duet=True, choir="chorus")
    assert r["vocal_tags"] == ["male and female duet vocals", "choir in chorus"]
    assert r["caption"].endswith("male and female duet vocals, choir in chorus")
    assert vocal_tags(False, "backing") == ["choir backing vocals"] and vocal_tags(False, "none") == []


def test_style_mix_route_mixes_and_rejects_unknown_genre():
    result = asyncio.run(main.music_style_mix(StyleMixRequest(main="balkan", second="synthwave", share=0.3, duet=True)))
    assert "synthwave influences" in result["caption"] and result["vocal_tags"] == ["male and female duet vocals"]
    with pytest.raises(HTTPException) as exc:
        asyncio.run(main.music_style_mix(StyleMixRequest(main="nope")))
    assert exc.value.status_code == 404
    with pytest.raises(HTTPException):
        asyncio.run(main.music_style_mix(StyleMixRequest(main="pop", second="nope")))


def test_duet_drops_single_lead_vocal_tags():
    r = blend_styles(GENRES["balkan"], GENRES["rock"], 0.5, duet=True)
    assert "passionate vocal" not in r["caption"] and "powerful vocal" not in r["caption"]
    assert r["caption"].endswith("male and female duet vocals")
    assert "silky vocal harmonies" in blend_styles(GENRES["rnb"], None, 0.3, duet=True)["caption"]


def test_second_style_never_adds_its_own_voice():
    r = blend_styles(GENRES["balkan"], GENRES["rock"], 0.5)
    assert "passionate vocal" in r["caption"] and "powerful vocal" not in r["caption"]


def test_mood_never_repeats_a_word():
    assert blend_styles(GENRES["dance"], GENRES["rock"], 0.3)["mood"] == "euphoric, energetic, raw"


def test_no_three_slider_steps_in_a_row_give_the_same_caption():
    captions = [blend_styles(GENRES["balkan"], GENRES["synthwave"], step / 100)["caption"] for step in range(10, 55, 5)]
    assert all(len({captions[i], captions[i + 1], captions[i + 2]}) > 1 for i in range(len(captions) - 2))


def test_unknown_genres_get_the_bulgarian_404():
    for request in (StyleMixRequest(main="nope"), StyleMixRequest(main="pop", second="nope")):
        with pytest.raises(HTTPException) as exc:
            asyncio.run(main.music_style_mix(request))
        assert exc.value.status_code == 404 and exc.value.detail == "Непознат жанр."
