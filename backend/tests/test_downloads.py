"""Downloads of generated files: parallel byte ranges, resumed after cuts, against a fake server.

No test reaches a real host: every client gets an httpx.MockTransport (conftest refuses the rest).
"""

import random
import threading

import httpx
import pytest

from app.services import composer, downloads, jobs, modal_video, songs

DATA = random.Random(7).randbytes(80_000)
URL = "https://acestep.example.modal.run/v1/audio?path=/tmp/acestep/api_audio/song.wav"
SPANS = [(first, first + 9_999) for first in range(0, 80_000, 10_000)]  # 8 ranges of 10 000 bytes


class Server:
    """Serves ``data``; ``faults`` maps a Range header ("" for none) to what goes wrong, in order:
    ("cut", n) sends n bytes and drops the connection, ("raise", exc) fails before answering,
    ("status", code) answers with that status."""

    def __init__(self, data=DATA, *, ranges=True, size_known=True, barrier=None):
        self.data, self.ranges, self.size_known, self.barrier = data, ranges, size_known, barrier
        self.faults: dict[str, list] = {}
        self.log: list[str] = []
        self.auth: list[str | None] = []
        self.hosts: list[str] = []
        self._lock = threading.Lock()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        asked = request.headers.get("range", "")
        with self._lock:
            self.log.append(asked)
            self.auth.append(request.headers.get("authorization"))
            self.hosts.append(request.url.host)
            fault = self.faults.get(asked, []).pop(0) if self.faults.get(asked) else None
        if self.barrier is not None and asked and asked != "bytes=0-0":
            self.barrier.wait()  # every range must be asked for before any is answered
        if fault and fault[0] == "raise":
            raise fault[1]("simulated", request=request)
        if fault and fault[0] == "status":
            return httpx.Response(fault[1])
        size = len(self.data)
        if asked and self.ranges:
            first, _, last = asked.removeprefix("bytes=").partition("-")
            first, last = int(first), min(int(last), size - 1) if last else size - 1
            body = self.data[first:last + 1]
            headers = {"content-range": f"bytes {first}-{last}/{size if self.size_known else '*'}"}
            status = 206
        else:
            body, headers, status = self.data, {}, 200
        headers["content-length"] = str(len(body))
        if fault and fault[0] == "cut":
            return httpx.Response(status, headers=headers, content=_cut(body[:fault[1]], request))
        return httpx.Response(status, headers=headers, content=body)


def _cut(sent: bytes, request: httpx.Request):
    yield sent
    raise httpx.RemoteProtocolError("peer closed connection without sending complete message body", request=request)


@pytest.fixture
def serve(monkeypatch):
    """Route every httpx.Client to a fake server and record how the clients were made."""
    real = httpx.Client
    made: list[dict] = []
    monkeypatch.setattr(downloads, "MIN_PART_BYTES", 1_000)
    monkeypatch.setattr(downloads, "RETRY_DELAY", 0.0)

    def install(server):
        def client(**kwargs):
            made.append(kwargs)
            return real(transport=httpx.MockTransport(server), **kwargs)

        monkeypatch.setattr(httpx, "Client", client)
        return made

    return install


def test_file_is_fetched_as_parallel_ranges_with_the_key(serve, tmp_path):
    server = Server(barrier=threading.Barrier(8, timeout=10))
    made = serve(server)
    target = tmp_path / "raw.wav.part"

    assert downloads.download_file(URL, target, headers={"Authorization": "Bearer k"}, max_bytes=10**9) == 80_000

    assert target.read_bytes() == DATA
    assert server.log[0] == "bytes=0-0"
    assert sorted(server.log[1:]) == sorted(f"bytes={a}-{b}" for a, b in SPANS)
    assert set(server.auth) == {"Bearer k"}
    assert made and all(kwargs["follow_redirects"] is False for kwargs in made)
    assert list(tmp_path.iterdir()) == [target]  # the pieces are joined and removed


def test_cut_ranges_resume_from_where_they_stopped(serve, tmp_path):
    server = Server()
    server.faults = {
        "bytes=0-0": [("raise", httpx.ConnectError)],
        "bytes=10000-19999": [("cut", 3_000)],
        "bytes=30000-39999": [("raise", httpx.ReadTimeout)],
        "bytes=50000-59999": [("cut", 0), ("raise", httpx.ConnectError)],
    }
    serve(server)
    target = tmp_path / "raw.wav.part"

    downloads.download_file(URL, target, max_bytes=10**9)

    assert target.read_bytes() == DATA
    assert "bytes=13000-19999" in server.log  # only the missing rest is asked for again
    assert server.log.count("bytes=30000-39999") == 2
    assert server.log.count("bytes=50000-59999") == 3
    assert list(tmp_path.iterdir()) == [target]


def test_a_range_that_keeps_failing_gives_up_and_a_later_call_resumes_it(serve, tmp_path, monkeypatch):
    monkeypatch.setattr(downloads, "MAX_STALLS", 3)
    target = tmp_path / "raw.wav.part"
    broken = Server()
    broken.faults = {"bytes=10000-19999": [("cut", 4_000)], "bytes=14000-19999": [("status", 503)] * 3}
    serve(broken)

    with pytest.raises(RuntimeError, match="503"):
        downloads.download_file(URL, target, max_bytes=10**9)
    assert broken.log.count("bytes=14000-19999") == 3

    healthy = Server()
    serve(healthy)
    downloads.download_file(URL, target, max_bytes=10**9)

    assert target.read_bytes() == DATA
    assert "bytes=14000-19999" in healthy.log
    assert "bytes=10000-19999" not in healthy.log  # the 4 000 bytes already on disk are kept


def test_server_without_ranges_streams_and_starts_over_after_a_cut(serve, tmp_path):
    server = Server(ranges=False)
    server.faults = {"": [("cut", 30_000)]}
    serve(server)
    target = tmp_path / "video.part"

    assert downloads.download_file(URL, target, max_bytes=10**9) == 80_000

    assert target.read_bytes() == DATA
    # The probe's whole-file answer is not read; the stream is cut; the server ignores Range: start over.
    assert server.log == ["bytes=0-0", "", "bytes=30000-"]


def test_stream_resumes_with_range_when_the_size_is_hidden(serve, tmp_path):
    server = Server(size_known=False)  # 206 with "bytes 0-0/*": ranges work, the size is unknown
    server.faults = {"": [("cut", 30_000)]}
    serve(server)
    target = tmp_path / "video.part"

    downloads.download_file(URL, target, max_bytes=10**9)

    assert target.read_bytes() == DATA
    assert server.log == ["bytes=0-0", "", "bytes=30000-"]


def test_size_limit_and_missing_files_fail_at_once(serve, tmp_path):
    server = Server()
    serve(server)
    with pytest.raises(downloads.DownloadTooLarge):
        downloads.download_file(URL, tmp_path / "big", max_bytes=50_000)
    assert server.log == ["bytes=0-0"]

    streamed = Server(ranges=False)
    serve(streamed)
    with pytest.raises(downloads.DownloadTooLarge):
        downloads.download_file(URL, tmp_path / "big", max_bytes=50_000)

    gone = Server()
    gone.faults = {"bytes=0-0": [("status", 404)]}
    serve(gone)
    with pytest.raises(httpx.HTTPStatusError):
        downloads.download_file(URL, tmp_path / "gone", max_bytes=10**9)
    assert gone.log == ["bytes=0-0"]  # a 404 is not retried: the container's file is gone


def test_redirect_is_never_followed_with_the_key(serve, tmp_path):
    seen: list[tuple[str, str | None]] = []

    def handler(request):
        seen.append((request.url.host, request.headers.get("authorization")))
        return httpx.Response(302, headers={"location": "https://elsewhere.example.com/file"})

    serve(handler)
    with pytest.raises(httpx.HTTPStatusError):
        downloads.download_file(URL, tmp_path / "x", headers={"Authorization": "Bearer k"}, max_bytes=10**9)
    assert seen == [("acestep.example.modal.run", "Bearer k")]


def test_composer_download_keeps_its_limit_and_sends_the_key_only_when_asked(serve, tmp_path, monkeypatch):
    server = Server()
    serve(server)
    composer._download(URL, tmp_path / "with-key", api_key="k")
    composer._download(URL, tmp_path / "without-key")
    assert (tmp_path / "with-key").read_bytes() == (tmp_path / "without-key").read_bytes() == DATA
    assert set(server.auth[:9]) == {"Bearer k"} and set(server.auth[9:]) == {None}

    monkeypatch.setattr(composer, "_MAX_DOWNLOAD_BYTES", 50_000)
    with pytest.raises(ValueError, match="1 GB assembly limit"):
        composer._download(URL, tmp_path / "big")


def test_finalize_song_survives_a_cut_and_keeps_only_the_finished_raw_file(serve, tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "ROOT", tmp_path)
    monkeypatch.setattr(songs, "master_track", lambda raw, folder, **_kw: {"source": raw.name})
    job = jobs.create("song", {"title": "Тест"}, 0.0)
    jobs.update(job.id, status="mastering", result={"audio_url": URL, "lyrics": "[Instrumental]"})
    server = Server()
    server.faults = {"bytes=20000-29999": [("cut", 2_500)]}
    serve(server)

    result = songs.finalize_song(job.id, ace_step_base_url="https://acestep.example.modal.run", ace_step_api_key="k")

    folder = songs.song_dir(job.id)
    assert (folder / "raw.wav").read_bytes() == DATA
    assert sorted(path.name for path in folder.iterdir()) == ["raw.wav", "song.json"]
    assert result["mastering"] == {"source": "raw.wav"} and "raw" in result["files"]
    assert set(server.auth) == {"Bearer k"} and "bytes=22500-29999" in server.log


def test_finalize_song_sends_no_key_to_a_cloud_media_host(serve, tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "ROOT", tmp_path)
    monkeypatch.setattr(songs, "master_track", lambda raw, folder, **_kw: {})
    job = jobs.create("song", {}, 0.0)
    jobs.update(job.id, status="mastering", result={"audio_url": "https://bucket.s3.amazonaws.com/song.mp3"})
    server = Server()
    serve(server)

    songs.finalize_song(job.id, ace_step_base_url="https://acestep.example.modal.run", ace_step_api_key="k")

    assert set(server.auth) == {None} and set(server.hosts) == {"bucket.s3.amazonaws.com"}


def test_raw_audio_path_skips_an_unfinished_download(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "ROOT", tmp_path)
    folder = songs.song_dir("job")
    folder.mkdir(parents=True)
    (folder / "raw.wav.part").write_bytes(b"x")
    (folder / "raw.wav.part.0-9999").write_bytes(b"x")
    assert songs.raw_audio_path("job") is None
    (folder / "raw.wav").write_bytes(b"x")
    assert songs.raw_audio_path("job") == folder / "raw.wav"


def test_modal_video_download_uses_ranges_and_its_key(serve, tmp_path):
    server = Server()
    serve(server)
    config = modal_video.ModalVideoConfig("https://ltx.example.modal.run", "video-key", enabled=True)
    target = tmp_path / "modal-scene.mp4"

    assert modal_video.download(config, "/v1/video/files/clip.mp4", target) == target

    assert target.read_bytes() == DATA
    assert set(server.auth) == {"Bearer video-key"} and len(server.log) == 9
    assert sorted(path.name for path in tmp_path.iterdir()) == ["modal-scene.mp4"]
