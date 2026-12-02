import shutil
import subprocess

import pytest

from app.services import composer


def test_ffmpeg_assembles_full_track_in_both_aspects(monkeypatch, tmp_path):
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("FFmpeg and ffprobe are required for the live assembly check")

    source_audio = tmp_path / "source.mp3"
    source_video = tmp_path / "source.mp4"
    subprocess.run(
        [ffmpeg, "-y", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=2", "-c:a", "libmp3lame", str(source_audio)],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [ffmpeg, "-y", "-f", "lavfi", "-i", "color=c=blue:s=320x240:r=12:d=1", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source_video)],
        check=True,
        capture_output=True,
    )
    monkeypatch.setattr(composer.jobs, "ROOT", tmp_path / "app-data")

    def copy_source(url, target, **_kwargs):
        shutil.copyfile(source_audio if url.endswith(".mp3") else source_video, target)

    monkeypatch.setattr(composer, "_download", copy_source)
    result = composer.compose_song_video(
        "ab31d9fd-312d-4565-97df-f7d197adeb02",
        audio_url="http://127.0.0.1:8001/song.mp3",
        video_url="https://cdn.novita.ai/scene.mp4",
        duration_seconds=2,
        lyrics="One local test line",
        ffmpeg=ffmpeg,
        ace_step_base_url="http://127.0.0.1:8001",
        ace_step_api_key="",
    )

    assert result["formats"] == ["16x9", "9x16"]
    # Duration comes from the real audio file, not the requested length.
    assert abs(result["duration_seconds"] - 2) < 0.2
    assert composer.lyrics_path("ab31d9fd-312d-4565-97df-f7d197adeb02").read_text(encoding="utf-8").strip() == "One local test line"
    for aspect, expected in (("16x9", "1280x720"), ("9x16", "720x1280")):
        output = composer.output_path("ab31d9fd-312d-4565-97df-f7d197adeb02", aspect)
        assert output.is_file() and output.stat().st_size > 1000
        probe = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0", str(output)],
            check=True,
            capture_output=True,
            text=True,
        )
        assert probe.stdout.strip() == expected


def _tools():
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("FFmpeg and ffprobe are required for the live assembly check")
    return ffmpeg, ffprobe


def _sources(ffmpeg, tmp_path, *, song_seconds, scene_filter):
    audio, video = tmp_path / "song.mp3", tmp_path / "scene.mp4"
    subprocess.run([ffmpeg, "-y", "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=44100:duration={song_seconds}",
                    "-c:a", "libmp3lame", str(audio)], check=True, capture_output=True)
    subprocess.run([ffmpeg, "-y", "-f", "lavfi", "-i", scene_filter, "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video)],
                   check=True, capture_output=True)
    return audio, video


def _compose(ffmpeg, tmp_path, monkeypatch, audio, video, **extra):
    monkeypatch.setattr(composer.jobs, "ROOT", tmp_path / "app-data")
    job_id = "5b2f0b4e-0c39-4a39-9d0e-3f1f1d6f2a10"
    result = composer.compose_song_video(
        job_id, audio_url="", video_url="", duration_seconds=1, lyrics=extra.pop("lyrics", ""), ffmpeg=ffmpeg,
        ace_step_base_url="http://127.0.0.1:8001", ace_step_api_key="", local_audio=audio, local_video=video, **extra,
    )
    return result, composer.output_path(job_id, "16x9")


def _frame_means(ffmpeg, video, *, crop="iw:ih:0:0"):
    """Mean brightness of every frame (of the crop), from an 8x8 grey decode."""
    raw = subprocess.run([ffmpeg, "-v", "error", "-i", str(video), "-vf", f"crop={crop},scale=8:8,format=gray",
                          "-f", "rawvideo", "-"], check=True, capture_output=True).stdout
    return [sum(raw[i:i + 64]) / 64 for i in range(0, len(raw) - 63, 64)]


def _frame_peaks(ffmpeg, video, *, crop):
    """Brightest pixel of every frame (of the crop), from a 128x24 grey decode: finds thin white text."""
    raw = subprocess.run([ffmpeg, "-v", "error", "-i", str(video), "-vf", f"crop={crop},scale=128:24,format=gray",
                          "-f", "rawvideo", "-"], check=True, capture_output=True).stdout
    size = 128 * 24
    return [max(raw[i:i + size]) for i in range(0, len(raw) - size + 1, size)]


def test_looped_scene_has_no_jump_at_the_seam(monkeypatch, tmp_path):
    ffmpeg, ffprobe = _tools()
    # The scene brightens steadily for 4 s: repeating it with a hard cut jumps from bright back to dark.
    audio, video = _sources(ffmpeg, tmp_path, song_seconds=9,
                            scene_filter="color=c=black:s=64x64:r=30:d=4,format=yuv420p,geq=lum=T*60:cb=128:cr=128")
    result, output = _compose(ffmpeg, tmp_path, monkeypatch, audio, video)

    means = _frame_means(ffmpeg, output)
    jumps = [abs(b - a) for a, b in zip(means, means[1:])]
    assert max(jumps) < 40, f"visible cut: brightness jumps by {max(jumps):.0f} between two frames"
    assert abs(result["duration_seconds"] - 9) < 0.2
    length = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(output)],
                            check=True, capture_output=True, text=True).stdout
    assert abs(float(length) - 9) < 0.2


def test_a_scene_too_short_to_crossfade_still_loops(monkeypatch, tmp_path):
    ffmpeg, _ffprobe = _tools()
    audio, video = _sources(ffmpeg, tmp_path, song_seconds=3, scene_filter="color=c=blue:s=64x64:r=30:d=1")
    result, output = _compose(ffmpeg, tmp_path, monkeypatch, audio, video)
    assert output.is_file() and abs(result["duration_seconds"] - 3) < 0.2


def test_crossfade_length_follows_the_scene():
    assert composer.crossfade_seconds(1.5) == 0
    assert composer.crossfade_seconds(2.0) == 0.5
    assert composer.crossfade_seconds(5.0) == 1.0
    assert composer.crossfade_seconds(10.0) == 1.0


def test_loop_burns_the_sung_line_at_its_time(monkeypatch, tmp_path):
    ffmpeg, _ffprobe = _tools()
    audio, video = _sources(ffmpeg, tmp_path, song_seconds=4, scene_filter="color=c=black:s=64x64:r=30:d=3")
    result, output = _compose(ffmpeg, tmp_path, monkeypatch, audio, video, lyrics="Тест", show_lyrics=True,
                              timing=[{"start": 1.5, "end": 3.0, "text": 'Тест: "а" \'б\''}])
    bottom = _frame_peaks(ffmpeg, output, crop="iw:ih/3:0:2*ih/3")
    assert bottom[9] < 40 and bottom[60] > 100, f"text peak at 0.3 s {bottom[9]}, at 2.0 s {bottom[60]}"
    assert result["lyrics_on_screen"] is True


def test_loop_without_text_draws_none(monkeypatch, tmp_path):
    ffmpeg, _ffprobe = _tools()
    audio, video = _sources(ffmpeg, tmp_path, song_seconds=4, scene_filter="color=c=black:s=64x64:r=30:d=3")
    result, output = _compose(ffmpeg, tmp_path, monkeypatch, audio, video, lyrics="Тест", show_lyrics=False,
                              timing=[{"start": 1.5, "end": 3.0, "text": "Тест"}])
    assert max(_frame_peaks(ffmpeg, output, crop="iw:ih/3:0:2*ih/3")) < 40
    assert result["lyrics_on_screen"] is False


def test_a_scene_with_a_longer_sound_track_still_loops_without_a_jump(monkeypatch, tmp_path):
    ffmpeg, _ffprobe = _tools()
    audio, _ = _sources(ffmpeg, tmp_path, song_seconds=9, scene_filter="color=c=black:s=64x64:r=30:d=1")
    video = tmp_path / "scene-with-sound.mp4"
    # Picture 4 s, sound 6 s: the file is 6 s long, but only 4 s of it can be blended.
    subprocess.run([ffmpeg, "-y", "-f", "lavfi", "-i", "color=c=black:s=64x64:r=30:d=4,format=yuv420p,geq=lum=T*60:cb=128:cr=128",
                    "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=44100:duration=6", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(video)], check=True, capture_output=True)
    _result, output = _compose(ffmpeg, tmp_path, monkeypatch, audio, video)
    means = _frame_means(ffmpeg, output)
    assert max(abs(b - a) for a, b in zip(means, means[1:])) < 40
