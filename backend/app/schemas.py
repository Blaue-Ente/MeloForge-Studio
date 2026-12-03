from typing import Literal
from uuid import UUID

from pydantic import AnyHttpUrl, BaseModel, Field

# Song languages ACE-Step 1.5 sings well enough for us (its VALID_LANGUAGES has all of them).
SongLanguage = Literal["bg", "en", "sr", "hr", "el", "ro", "tr"]
ProviderName = Literal["ollama", "openrouter", "novita", "nvidia", "huggingface", "custom"]


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1, max_length=30000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=40)
    provider: ProviderName | None = None
    model: str | None = Field(default=None, max_length=160)
    mode: Literal["local_first", "hybrid", "cloud_quality"] | None = None
    max_output_tokens: int = Field(default=700, ge=16, le=4096)
    max_cost_usd: float | None = Field(default=None, ge=0, le=100)


class VideoRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=800)
    negative_prompt: str = Field(default="", max_length=500)
    size: Literal["832*480", "480*832", "624*624", "1280*720", "720*1280", "1920*1080", "1080*1920"] = "1280*720"
    duration: int = Field(default=5, ge=4, le=15)
    # Novita video model and resolution; None = the model saved in Resource Manager and its default resolution.
    video_model: str | None = Field(default=None, max_length=60)
    resolution: Literal["480P", "768P", "2K"] | None = None
    seed: int | None = Field(default=None, ge=0, le=2147483647)
    max_cost_usd: float | None = Field(default=None, ge=0, le=100)


class SongRequest(BaseModel):
    title: str = Field(default="", max_length=120)
    prompt: str = Field(min_length=3, max_length=1200)
    genre: str = Field(default="", max_length=80)
    mood: str = Field(default="", max_length=80)
    language: SongLanguage = "bg"
    # Duet marker for the lyric timing; the duet itself is in the lyrics tags and the caption.
    duet: bool = False
    # Bilingual duet: the female voice sings in this language; empty = the song language.
    duet_language: SongLanguage | Literal[""] = ""
    duration_seconds: int = Field(default=45, ge=10, le=600)
    lyrics: str = Field(default="", max_length=10000)
    instrumental: bool = False
    # Optional musical metadata. ACE-Step treats these as anchors; leave empty to let it choose.
    bpm: int | None = Field(default=None, ge=30, le=300)
    key_scale: str = Field(default="", max_length=24, pattern=r"^$|^[A-Ga-g][#b]?\s?(m|min|minor|maj|major|Major|Minor)?$")
    time_signature: Literal["2", "3", "4", "6"] | None = None
    seed: int | None = Field(default=None, ge=0, le=2147483647)
    inference_steps: int = Field(default=8, ge=1, le=20)
    master_preset: Literal["streaming", "apple", "broadcast"] = "streaming"
    max_cost_usd: float | None = Field(default=None, ge=0, le=100)


class LyricsDraftRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=1200)
    title: str = Field(default="", max_length=120)
    genre: str = Field(default="", max_length=80)
    mood: str = Field(default="", max_length=80)
    language: SongLanguage = "bg"
    duration_seconds: int = Field(default=90, ge=10, le=600)
    provider: ProviderName | None = None
    max_cost_usd: float | None = Field(default=None, ge=0, le=100)
    # Optional trend brief from /api/v1/music/trends to steer themes and structure.
    themes: list[str] = Field(default_factory=list, max_length=8)
    structure: str = Field(default="", max_length=300)
    lyric_style: str = Field(default="", max_length=600)
    # Free text from the person: what the song is about, for whom, who is singing.
    story: str = Field(default="", max_length=1500)
    duet: bool = False
    # Bilingual duet: the female voice sings in this language; empty = the song language.
    duet_language: SongLanguage | Literal[""] = ""
    choir: Literal["none", "backing", "chorus"] = "none"


class DirectorNoteRequest(BaseModel):
    song_job_id: str = Field(min_length=1, max_length=64)
    kind: Literal["lyrics", "atelier"]
    mode: Literal["stills", "mixed", "video"] = "stills"
    provider: ProviderName | None = None


class StyleMixRequest(BaseModel):
    main: str = Field(min_length=2, max_length=40, pattern=r"^[a-z0-9_-]+$")
    second: str = Field(default="", max_length=40, pattern=r"^[a-z0-9_-]*$")
    share: float = Field(default=0.3, ge=0.1, le=0.5)
    duet: bool = False
    choir: Literal["none", "backing", "chorus"] = "none"


class TrendRequest(BaseModel):
    genre: str = Field(min_length=2, max_length=40, pattern=r"^[a-z0-9_-]+$")
    language: SongLanguage = "bg"
    analyze: bool = True
    refresh: bool = False
    provider: ProviderName | None = None
    max_cost_usd: float | None = Field(default=None, ge=0, le=100)


class ComposeRequest(BaseModel):
    song_job_id: UUID
    video_job_id: UUID
    show_lyrics: bool = True  # the song text at the bottom, at the times it is sung


class AtelierPublishRequest(BaseModel):
    """Prepare a finished clip for posting: Atelier writes the files into one folder per song."""

    # visualizer / loop: a MeloForge composition job; atelier: a clip Atelier made itself
    kind: Literal["visualizer", "loop", "atelier"]
    job_id: UUID | None = None
    project: str | None = Field(default=None, pattern=r"^[^/\\]{1,120}$")


class AtelierPublishOpen(BaseModel):
    folder: str = Field(min_length=3, max_length=500)


class AtelierAudioRequest(BaseModel):
    """Put a song (e.g. a voice swap of the clip's song, same length) into a finished Atelier clip."""

    song_job_id: UUID


class ElevenLabsKey(BaseModel):
    key: str = Field(min_length=10, max_length=200)


class ElevenLabsImport(BaseModel):
    voice_id: str = Field(min_length=4, max_length=64, pattern=r"^[A-Za-z0-9_]+$")
    name: str = Field(default="", max_length=60)
    language: Literal["bg", "en"] = "bg"
    consent: bool = False


class VoiceSongRequest(BaseModel):
    """Re-sing a finished song in a saved voice profile (local Seed-VC)."""

    song_job_id: UUID
    voice_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    # The shift moves the sung melody, so only whole octaves keep it in the song's key.
    semitones: int = Field(default=0, ge=-12, le=12, multiple_of=12)
    # Duet / choir: optional second voice and per-section parts {section index: mode}.
    voice_b_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    semitones_b: int = Field(default=0, ge=-12, le=12, multiple_of=12)
    parts: dict[int, Literal["A", "B", "AB", "harmony", "choir", "original"]] = Field(default_factory=dict, max_length=40)
    # Per-line overrides {line index: mode}; line indices follow /song-sections "lines".
    line_parts: dict[int, Literal["A", "B", "AB", "harmony", "choir", "original"]] = Field(default_factory=dict, max_length=200)
    # Diatonic harmony (in the song's key) used by "harmony" and "choir" parts.
    harmony: Literal["off", "third", "fifth", "sixth"] = "third"
    quality: Literal["fast", "balanced", "best"] = "balanced"
    vocal_gain_db: float = Field(default=0.0, ge=-6, le=6)
    master_preset: Literal["streaming", "apple", "broadcast"] = "streaming"


class AtelierVideoRequest(BaseModel):
    """Music video through Atelier. Paid work there always waits for an explicit confirm."""

    song_job_id: UUID
    # "lyrics": a lyrics clip, 8-12 reused pictures, word-timed lines and slow moves drawn by Vork (local)
    mode: Literal["stills", "mixed", "video", "lyrics"] = "mixed"
    aspect: Literal["16x9", "9x16"] = "16x9"
    lyrics_on_screen: bool = True
    local_only: bool = False
    budget_usd: float = Field(default=1.05, ge=0, le=20)
    notes: str = Field(default="", max_length=1000)
    # Which Atelier provider renders the moving shots (None = Atelier's default, fal), e.g. fal, novita, modal-ltx.
    # The list comes from Atelier (/api/v1/atelier/video-models); fal <-> novita back each other up, Modal has no backup.
    video_provider: str | None = Field(default=None, pattern=r"^[a-z0-9-]{1,40}$")
    video_model: str | None = Field(default=None, max_length=120)
    # Singing close-ups (lip-sync): mixed = some sung lines, singing = every sung line, story = none.
    sing_mode: Literal["mixed", "singing", "story"] = "mixed"
    # A singer from Atelier's library (/api/v1/atelier/singers): one face in every singing shot.
    singer_id: str | None = Field(default=None, pattern=r"^[a-z0-9-]{1,80}$")
    # Atelier's lip-sync model id (/api/v1/atelier/lipsync-models); None = no singing shots.
    lipsync_model: str | None = Field(default=None, max_length=80)


class LyricsEdit(BaseModel):
    lyrics: str = Field(min_length=1, max_length=10000)


class VisualizerRequest(BaseModel):
    """Free local music video from a finished song (no AI video provider)."""

    song_job_id: UUID
    style: Literal["spectrum", "wave", "pulse"] = "spectrum"
    palette: Literal["neon", "sunset", "ocean", "mono"] = "neon"
    show_lyrics: bool = False
    title: str | None = Field(default=None, max_length=120)
    subtitle: str | None = Field(default=None, max_length=120)


class ProviderConfigUpdate(BaseModel):
    provider: Literal["openrouter", "novita", "nvidia", "huggingface", "custom"]
    # Own OpenAI-compatible endpoint only (provider "custom"), e.g. https://...modal.direct/v1
    base_url: AnyHttpUrl | None = None
    # Empty = keep the key already stored for this provider (only the model/prices change).
    api_key: str | None = Field(default=None, max_length=500)
    model: str = Field(min_length=1, max_length=180)
    input_usd_per_1m: float | None = Field(default=None, ge=0, le=10000)
    output_usd_per_1m: float | None = Field(default=None, ge=0, le=10000)
    novita_video_cost_per_second_usd: float | None = Field(default=None, ge=0, le=100)
    # Default Novita video model (e.g. "MiniMax-H3").
    novita_video_model: str | None = Field(default=None, max_length=120)


class AceStepConfigUpdate(BaseModel):
    base_url: AnyHttpUrl
    model: str = Field(min_length=1, max_length=180)
    api_key: str | None = Field(default=None, max_length=500)
    cost_per_second_usd: float = Field(default=0, ge=0, le=100)
    # True only when the ACE-Step server was started with its 5Hz LM (ACESTEP_INIT_LLM).
    lm_enabled: bool = False


class RuntimeSettingsUpdate(BaseModel):
    """User-controlled routing preferences. Provider keys deliberately never pass this boundary."""

    default_mode: Literal["local_first", "hybrid", "cloud_quality"] | None = None
    max_task_budget_usd: float | None = Field(default=None, ge=0.1, le=100)
    allow_cloud_fallback: bool | None = None
    atelier_base_url: str | None = Field(default=None, max_length=200, pattern=r"^https?://(127\.0\.0\.1|localhost|\[::1\])(:\d{1,5})?/?$")
    primary_cloud_provider: Literal["openrouter", "novita", "nvidia", "huggingface", "custom"] | None = None
    video_provider: Literal["auto", "novita", "modal"] | None = None


class EngineChoice(BaseModel):
    task: Literal["lyrics", "music", "video"]
    choice: str = Field(min_length=1, max_length=200)  # "auto" or "provider|model" from GET /api/v1/engines


class StudioDraftRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=1200)
    genre: str = Field(default="", max_length=80)
    mood: str = Field(default="", max_length=80)
    duration_seconds: int = Field(default=30, ge=10, le=600)
