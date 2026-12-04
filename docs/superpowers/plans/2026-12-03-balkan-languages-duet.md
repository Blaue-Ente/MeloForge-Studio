# Balkan languages and bilingual duets Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:**
- Songs can be made in `bg`, `en`, `sr`, `hr`, `el`, `ro` and `tr`.
- A duet can give the female voice its own language.

**Architecture:**
- One `SongLanguage` literal in `schemas.py` and one optional `duet_language`.
- The lyrics writer gets the language names and a bilingual-duet instruction.
- One helper picks the Whisper language: auto for a bilingual duet.
- The React forms get the new pickers.

**Tech Stack:** FastAPI + Pydantic, pytest (from `backend`, `PYTHONPATH=.`), React + TypeScript (`npm run build`).

**Spec:** `docs/superpowers/specs/2026-12-03-balkan-languages-duet-design.md`

## Global Constraints
- Languages exactly `bg, en, sr, hr, el, ro, tr`.
- Chorus language = `language`.
- Female voice = `duet_language`.
- Tests never touch the network or real keys (`backend/tests/conftest.py`).

## Review Focus
- `duet_language` equal to `language` must behave as a one-language song: no bilingual instruction, Whisper keeps the language.
- `duet_language` set while `duet` is false must be ignored by the writer and by Whisper.
- An old job payload without `duet_language` must still time lyrics with its language.
- Trend requests in the new languages must validate. Before this change the UI would hit 422.
- Fast mode: switching the duet off must clear the second language.

---

### Task 1: Backend languages, duet language, Whisper helper

**Files:**
- Modify: `backend/app/schemas.py`
- Modify: `backend/app/services/lyrics.py`
- Modify: `backend/app/services/trends.py:188`
- Modify: `backend/app/main.py:560`
- Modify: `backend/app/services/song_package.py:107`
- Modify: `backend/app/services/songs.py:123`
- Test: `backend/tests/test_languages.py`

**Produces:**
- `SongLanguage` (`schemas.py`).
- `LANGUAGE_NAMES` with seven entries.
- `lyrics_writer_messages(..., duet_language: str = "")`.
- `whisper_language(payload: dict) -> str` in `lyrics.py`.

- [ ] Tests (fail first):
  - the request schemas accept `sr` and `el`, and reject `mk`;
  - the bilingual duet prompt names Bulgarian and Serbian, and keeps the chorus in Bulgarian;
  - the same-language duet and the no-duet case give no bilingual text;
  - Serbian asks for Latin script;
  - `whisper_language` returns `""` only for a duet whose `duet_language` differs from `language`, `"bg"` for an old payload;
  - the trend prompt names Greek for `el`.
- [ ] Implement the schema, writer, helper, trends and the three call sites.
- [ ] Run `pytest -q` from `backend` with `PYTHONPATH=.`. Expected: all pass.
- [ ] Commit.

### Task 2: Frontend pickers

**Files:**
- Modify: `frontend/src/FastMode.tsx`
- Modify: `frontend/src/App.tsx`
- Create: `frontend/src/languages.ts`, which exports `SONG_LANGUAGES` and `type SongLanguage`.

- [ ] In fast mode:
  - chips for the seven languages;
  - when duet is on, a row "Женският глас пее на" with "Същия" and the others;
  - send `duet_language` with the lyrics and song requests;
  - a change drops the AI draft;
  - turning the duet off clears the second language.
- [ ] In Music Studio:
  - the language select gets the seven languages;
  - a select for the female voice language, shown when `mix.duet` is on;
  - send `duet_language` with the lyrics and song requests.
- [ ] Run `npm run build` in `frontend`. Expected: no type errors.
- [ ] Commit.
