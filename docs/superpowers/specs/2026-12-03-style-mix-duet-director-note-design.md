# Style mix, duet and choir, AI director's note — design

## Why
Nikolay wants songs that blend two styles (e.g. Balkan pop with a synthwave touch), songs sung as a duet or with
a choir, and a quick way to fill "Бележки към режисьора" for a clip from the song's own lyrics instead of typing it.

## Goals
1. **Second style, optional.** Next to the main genre: "+ Добави втори стил", a second genre picker and a slider
   for its influence, 10–50 % (default 30 %). Above 50 % the second style would be the main one, so the slider stops there.
   In **Бърз режим** and **Music Studio**.
2. **Дует** on/off: a male and a female voice share the verses and sing the chorus together. In Fast mode it
   replaces the single-singer choice while on.
3. **Хор** on/off, with "в заден план" (backing throughout) or "в припева" (chorus only).
4. **AI director's note** on the video page: a button "Напиши с AI" next to "Бележки към режисьора" (lyrics clip and
   Atelier clip). It reads the song's lyrics and writes 1–3 short sentences fitting the chosen kind and mode.

## Non-goals
- No AI blending of the style text (picked: computed, free, predictable).
- Hit analysis stays on the main genre only.
- No change to how ACE-Step itself works; everything goes through the caption tags and the lyrics text.

## Approaches (style mix)
1. **Computed blend (picked).** Free and instant; the same slider position always gives the same caption.
2. AI writes the blended caption: more flexible, ~$0.001 per song and different each time. Not picked.

## How it works
- **Blend** (backend, pure function, also used by Fast mode): `blend_styles(main, second, share)` returns caption,
  mood and BPM range.
  - Caption: the main preset's tags first, then `round(len(second_tags) * share * 2)` of the second preset's tags
    (at 50 % all of them, at 10 % one or two), then `"<main> with <second> influences"`. Duplicates dropped.
  - BPM range and mood are weighted by the share (mood: main mood, plus the second's first mood word at ≥ 30 %).
  - Exposed as `POST /api/v1/music/style-mix` so both pages show the same caption before the song is made.
- **Duet / choir → caption tags**: duet `male and female duet vocals`; choir backing `choir backing vocals`,
  chorus only `choir in chorus`.
- **Duet / choir → lyrics**: the lyrics writer gets `duet` and `choir` flags. Duet: verse tags name the singer
  (`[Verse 1 - male]`, `[Verse 2 - female]`, `[Chorus - duet]`); choir: `[Chorus - choir]` (chorus only) or a
  line asking for backing choir. Lyrics the person typed themselves are not rewritten; only the caption tags change.
- **Director's note**: `POST /api/v1/music/director-note` {song_job_id, kind: lyrics|atelier, mode} → {notes,
  provider, model, estimated_cost_usd}. Uses the same routed text model as the lyrics writer, max ~200 output
  tokens, answer in Bulgarian, ≤ 400 characters. Lyrics clip: pictures, place, light, mood. Atelier mixed/video:
  scenes, characters, camera movement. Stills: places and moments. Replaces the field's text only after the click; the
  person can edit it. Price shows in the notice like the lyrics writer's.

## Constraints
- Paid text calls only on the person's click (the note costs well under a cent).
- Tests never touch the network (conftest).

## Left to the builder
- Exact UI layout (keep the existing form style), slider step (5 %), wording of the notices.
