# Balkan languages and bilingual duets (short design)

**Intent.** Nikolay wants Balkan duets: one voice sings in Bulgarian, the other in, for example,
Serbian. Plain songs should also be possible in the main Balkan languages.

**Today.** A song has one `language` (`bg` or `en`). It goes to the lyrics writer, to ACE-Step as
`vocal_language` and to faster-whisper for the lyric timing. A duet is only a writer instruction:
sections tagged `[Verse 1 - male]`, `[Verse 2 - female]`, `[Chorus - duet]`. ACE-Step sings both
voices in one run.

## Goals
- Song languages: `bg`, `en`, `sr`, `hr`, `el`, `ro`, `tr`. ACE-Step 1.5 supports all of them
  (`acestep/constants.py` `VALID_LANGUAGES`).
- Bilingual duet: the male voice sings in the song language, the female voice in a second
  language. The chorus is sung together in the song language (choice **B**, picked by Nikolay).

## Non-goals
- Macedonian and Albanian: ACE-Step has no such language.
- Chorus alternating languages line by line (choice A). Can be tried later with a paid sample.
- The ElevenLabs voice import language and the Atelier side stay as they are.

## Approaches
- **A** chorus alternates languages line by line: the most Balkan sound, but the riskiest for
  pronunciation.
- **B** (picked) chorus in one language, sung by both voices, while the verses use each voice's
  language. The safest for quality.
- **C** chorus split in halves, one per language.

## Design
- `schemas.py`: `SongLanguage = Literal["bg","en","sr","hr","el","ro","tr"]` for `SongRequest`,
  `LyricsDraftRequest` and `TrendRequest`. New `duet_language: SongLanguage | "" = ""` on
  `SongRequest` and `LyricsDraftRequest`:
  - it is the female voice's language;
  - empty, or equal to `language`, means a one-language song.
- `lyrics.py`:
  - `LANGUAGE_NAMES` covers all seven languages.
  - Serbian is written in Latin script. *My call: most Serbian pop and folk lyrics online use Latin.*
  - With `duet` and a different `duet_language`, the writer gets this instruction: male verses in
    the song language, female verses in the second language, `[Chorus - duet]` in the song
    language. Each tag names the language as well, e.g. `[Verse 2 - female, Serbian]`.
  - `duet_language` without `duet` is ignored.
- ACE-Step: `vocal_language` stays the song language, i.e. the chorus language. *My call:
  `unknown` is untried; check it with a paid sample later.*
- Whisper timing: one helper `whisper_language(payload)` returns `""` (auto-detect) for a bilingual
  duet, else the song language. `song_package` and the voice swap in `songs.py` use it.
- Trends: the analysis summary/themes are written in the chosen language (`LANGUAGE_NAMES`).
- Frontend:
  - Fast mode: language chips for the seven languages. With "Дует" checked, a second row
    "Женският глас пее на" offers "същия" or another language.
  - Music Studio: the same as a select next to the language select, shown only for a duet.
  - Both send `duet_language` to the lyrics and song requests.
  - Changing it drops an AI draft, as the language change does now.

## Left to the builder
Labels and layout details; test names.
