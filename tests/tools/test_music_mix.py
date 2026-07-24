"""Focused tests for Phase 3B2 — local background music + narration ducking.

Synthetic fixtures put narration in a 400 Hz band and music in a 3 kHz
band so the two can be measured independently via FFT band isolation.
The narration invariant is proven against a control encode that runs the
IDENTICAL narration chain (aformat → apad → atrim → asetpts → same AAC
settings) without music. Whole-file RMS is never used.
"""

import hashlib
import json
import logging
import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest

from lib.music_settings import MusicSettings, MusicSettingsError
from tools.video.video_compose import VideoCompose

REPO = Path(__file__).resolve().parents[2]
PROJECT = REPO / "projects" / "cinematic-ministry-audio-test"
NARRATION_FIXTURE = REPO / "projects" / "voice-previews" / "elevenlabs" / \
    "fred-ministry-narrator-preview.mp3"

NARRATION_HZ = 400.0
MUSIC_HZ = 3000.0
SPEECH_WINDOW = (3.0, 6.0)  # narration burst inside the 10 s unit fixture


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def test_defaults_validate_and_bypass():
    s = MusicSettings().validate()
    assert not s.has_music
    assert s.music_gain_db == -10.0 and s.ducking_enabled


@pytest.mark.parametrize("url", [
    "http://x.test/a.mp3", "https://x.test/a.mp3", "ftp://x/a.mp3",
    "file:///C:/a.mp3", "data:audio/mp3;base64,AAAA",
])
def test_url_music_paths_rejected(url):
    with pytest.raises(MusicSettingsError, match="local file"):
        MusicSettings(music_path=url).validate()


@pytest.mark.parametrize("gain", [-50.0, -7.9, 0.0, float("inf")])
def test_music_gain_bounds(gain):
    with pytest.raises(MusicSettingsError, match="music_gain_db"):
        MusicSettings(music_gain_db=gain).validate()


@pytest.mark.parametrize("field", ["music_fade_in_seconds", "music_fade_out_seconds"])
@pytest.mark.parametrize("value", [-0.1, 11.0])
def test_fade_bounds(field, value):
    with pytest.raises(MusicSettingsError, match=field):
        MusicSettings(**{field: value}).validate()


def test_ducking_enabled_must_be_bool():
    with pytest.raises(MusicSettingsError, match="ducking_enabled"):
        MusicSettings(ducking_enabled="yes").validate()


def test_roundtrip_and_unknown_key(tmp_path):
    s = MusicSettings(music_path="assets/bed.wav", music_gain_db=-14.0,
                      music_fade_in_seconds=0.0, music_fade_out_seconds=3.0,
                      ducking_enabled=False)
    s.save(tmp_path)
    assert MusicSettings.load(tmp_path) == s
    (tmp_path / "music_settings.json").write_text(
        '{"music_path": "", "music_provider": "x"}', encoding="utf-8")
    with pytest.raises(MusicSettingsError, match="Unknown music settings key"):
        MusicSettings.load(tmp_path)


def test_relative_path_resolves_from_project(tmp_path):
    s = MusicSettings(music_path="assets/bed.wav")
    assert s.resolve_music_path(tmp_path) == tmp_path / "assets" / "bed.wav"
    absolute = tmp_path / "abs.wav"
    assert MusicSettings(music_path=str(absolute)).resolve_music_path(
        tmp_path) == absolute
    assert MusicSettings().resolve_music_path(tmp_path) is None


# ---------------------------------------------------------------------------
# Graph construction (approved shape)
# ---------------------------------------------------------------------------

def test_graph_shape_with_narration_and_ducking():
    g = VideoCompose._build_music_graph(MusicSettings(music_path="x.wav"),
                                        10.0, has_narration=True)
    assert g.startswith("[0:a:0]")
    assert "apad,atrim=duration=10.000000,asetpts=PTS-STARTPTS,asplit=2[nar][key]" in g
    assert "sidechaincompress=threshold=0.03:ratio=5:attack=20:release=600" in g
    assert "amix=inputs=2:duration=first:dropout_transition=0:normalize=0" in g
    assert "volume=-10.0dB" in g
    # Narration branch has no gain/compressor: the only volume filter is
    # in the music chain, after [1:a].
    narration_branch = g.split(";")[0]
    for forbidden in ("volume", "compress", "loudnorm", "alimiter"):
        assert forbidden not in narration_branch


def test_graph_zero_fades_omitted_and_clamped():
    s = MusicSettings(music_path="x.wav", music_fade_in_seconds=0.0,
                      music_fade_out_seconds=0.0)
    g = VideoCompose._build_music_graph(s, 10.0, has_narration=True)
    assert "afade" not in g
    s2 = MusicSettings(music_path="x.wav", music_fade_out_seconds=10.0)
    g2 = VideoCompose._build_music_graph(s2, 4.0, has_narration=False)
    assert "afade=t=out:st=0.000:d=4.000" in g2  # clamped, never negative


def test_graph_without_narration_has_no_sidechain():
    g = VideoCompose._build_music_graph(MusicSettings(music_path="x.wav"),
                                        8.0, has_narration=False)
    assert "sidechaincompress" not in g and "[0:a:0]" not in g
    assert g.startswith("[1:a]") and g.endswith("[aout]")


def test_graph_ducking_disabled_still_mixes_unnormalized():
    s = MusicSettings(music_path="x.wav", ducking_enabled=False)
    g = VideoCompose._build_music_graph(s, 10.0, has_narration=True)
    assert "sidechaincompress" not in g
    assert "normalize=0" in g


# ---------------------------------------------------------------------------
# Synthetic AV fixtures + band measurement
# ---------------------------------------------------------------------------

def _run(cmd):
    proc = subprocess.run(cmd, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr[-400:]


def _make_video(path: Path, duration: float, narration: bool,
                speech=SPEECH_WINDOW, audio_duration: float | None = None):
    """Color video; optional 400 Hz narration burst inside speech window."""
    cmd = ["ffmpeg", "-y", "-v", "error",
           "-f", "lavfi", "-i",
           f"color=c=0x203040:size=320x180:rate=30:duration={duration}"]
    if narration:
        expr = (f"0.35*sin({NARRATION_HZ}*2*PI*t)"
                f"*between(t\\,{speech[0]}\\,{speech[1]})")
        cmd += ["-f", "lavfi", "-i",
                f"aevalsrc={expr}:s=48000:d={audio_duration or duration}",
                "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "192k"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)]
    _run(cmd)


def _make_music(path: Path, duration: float):
    _run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
          f"sine=frequency={MUSIC_HZ}:duration={duration}",
          "-af", "volume=0.3", "-c:a", "pcm_s16le", str(path)])


def _project(tmp_path: Path, music: Path | None = None, **kwargs) -> Path:
    (tmp_path / "project.json").write_text("{}", encoding="utf-8")
    if music is not None:
        MusicSettings(music_path=str(music), **kwargs).save(tmp_path)
    return tmp_path


def _decode_mono(path: Path, tmp: Path) -> tuple[np.ndarray, int]:
    wav = tmp / f"{path.stem}.decode.wav"
    _run(["ffmpeg", "-y", "-v", "error", "-i", str(path), "-map", "a:0",
          "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le", str(wav)])
    with wave.open(str(wav), "rb") as fh:
        sr = fh.getframerate()
        data = np.frombuffer(fh.readframes(fh.getnframes()), dtype=np.int16)
    return data.astype(np.float64) / 32768.0, sr


def _band_db(samples, sr, freq, window, bandwidth=120.0):
    seg = samples[int(window[0] * sr):int(window[1] * sr)]
    spectrum = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) ** 2
    freqs = np.fft.rfftfreq(len(seg), 1 / sr)
    band = spectrum[(freqs >= freq - bandwidth) & (freqs <= freq + bandwidth)]
    return 10 * np.log10(band.mean() + 1e-12)


def _mix(project: Path, video: Path) -> object:
    return VideoCompose()._mix_background_music(video)


# ---------------------------------------------------------------------------
# Bypass, validation, and failure contract
# ---------------------------------------------------------------------------

def test_no_music_bypass_is_bitwise_and_silent(tmp_path, caplog):
    _project(tmp_path)  # no music_settings.json at all
    video = tmp_path / "renders" / "out.mp4"
    video.parent.mkdir()
    _make_video(video, 3.0, narration=True)
    before = hashlib.sha256(video.read_bytes()).hexdigest()
    with caplog.at_level(logging.WARNING):
        assert _mix(tmp_path, video) is None
    assert hashlib.sha256(video.read_bytes()).hexdigest() == before
    assert not caplog.records  # no warning spam


def _assert_failed_cleanly(result, video: Path, needle: str):
    assert result is not None and not result.success
    assert needle in result.error
    assert not video.exists()  # no partial/silent output at the final path
    assert not list(video.parent.glob("*.tmp.mp4"))  # temps removed


def test_missing_music_file_fails_sanitized(tmp_path):
    _project(tmp_path, music=Path("assets/absent.mp3"))
    video = tmp_path / "renders" / "out.mp4"
    video.parent.mkdir()
    _make_video(video, 3.0, narration=True)
    result = _mix(tmp_path, video)
    _assert_failed_cleanly(result, video, "absent.mp3")
    assert str(tmp_path) not in result.error  # basename only, no abs path


def test_unsupported_and_corrupt_music_fail(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "notes.txt").write_text("x", encoding="utf-8")
    _project(tmp_path, music=Path("assets/notes.txt"))
    video = tmp_path / "renders" / "out.mp4"
    video.parent.mkdir()
    _make_video(video, 3.0, narration=False)
    _assert_failed_cleanly(_mix(tmp_path, video), video, "notes.txt")

    corrupt = tmp_path / "assets" / "corrupt.mp3"
    corrupt.write_bytes(b"\x00" * 2048)
    MusicSettings(music_path="assets/corrupt.mp3").save(tmp_path)
    _make_video(video, 3.0, narration=False)
    _assert_failed_cleanly(_mix(tmp_path, video), video, "corrupt.mp3")


def test_narration_longer_than_video_fails_safely(tmp_path):
    (tmp_path / "assets").mkdir()
    _make_music(tmp_path / "assets" / "bed.wav", 5.0)
    _project(tmp_path, music=Path("assets/bed.wav"))
    video = tmp_path / "renders" / "out.mp4"
    video.parent.mkdir()
    _make_video(video, 4.0, narration=True, speech=(0.5, 4.5),
                audio_duration=5.0)  # audio overruns video by ~1 s
    _assert_failed_cleanly(_mix(tmp_path, video), video, "refusing to cut narration")


# ---------------------------------------------------------------------------
# Mix behavior on synthetic fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def mixed_project(tmp_path):
    """10 s video, 400 Hz narration burst at 3–6 s, 4 s music bed (loops)."""
    (tmp_path / "assets").mkdir()
    _make_music(tmp_path / "assets" / "bed.wav", 4.0)  # shorter → must loop
    _project(tmp_path, music=Path("assets/bed.wav"),
             music_fade_in_seconds=0.5, music_fade_out_seconds=0.5)
    video = tmp_path / "renders" / "out.mp4"
    video.parent.mkdir()
    _make_video(video, 10.0, narration=True)
    result = _mix(tmp_path, video)
    assert result is not None and result.success, getattr(result, "error", None)
    return {"video": video, "tmp": tmp_path, "result": result}


def test_mixed_output_streams_mapping_and_duration(mixed_project):
    video = mixed_project["video"]
    streams = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=index,codec_type,codec_name,sample_rate", "-of", "json",
         str(video)], capture_output=True, text=True, check=True).stdout
    info = json.loads(streams)["streams"]
    assert [s["codec_type"] for s in info] == ["video", "audio"]
    assert info[0]["codec_name"] == "h264"  # stream-copied video
    assert info[1]["codec_name"] == "aac"
    assert info[1]["sample_rate"] == "48000"
    vdur = VideoCompose._probe_stream_duration(video, "v:0")
    adur = VideoCompose._probe_stream_duration(video, "a:0")
    assert abs(vdur - 10.0) < 0.1      # video duration unchanged
    assert adur >= 10.0 - 0.25         # audio covers D (music loops past 4 s)


def test_music_loops_to_cover_timeline(mixed_project):
    samples, sr = _decode_mono(mixed_project["video"], mixed_project["tmp"])
    late_music = _band_db(samples, sr, MUSIC_HZ, (8.5, 9.5))
    assert late_music > -55  # 4 s bed still audible at 9 s → looped


def test_duck_reduction_recovery_and_narration_invariant(mixed_project, tmp_path):
    samples, sr = _decode_mono(mixed_project["video"], mixed_project["tmp"])
    pre = _band_db(samples, sr, MUSIC_HZ, (1.0, 2.6))
    during = _band_db(samples, sr, MUSIC_HZ, (3.4, 5.6))
    post = _band_db(samples, sr, MUSIC_HZ, (7.0, 9.0))
    reduction = pre - during
    recovery = post - during
    assert reduction >= 8.0, f"duck reduction {reduction:.1f} dB < 8 dB"
    assert recovery >= 6.0, f"duck recovery {recovery:.1f} dB < 6 dB"

    # Narration invariant vs a control encode through the IDENTICAL chain
    # (aformat → apad → atrim → asetpts → same AAC settings), no music.
    control = mixed_project["tmp"] / "control.mp4"
    base = mixed_project["tmp"] / "renders" / "base_for_control.mp4"
    _make_video(base, 10.0, narration=True)
    _run(["ffmpeg", "-y", "-v", "error", "-i", str(base), "-filter_complex",
          f"[0:a:0]{VideoCompose._AUDIO_FMT},apad,atrim=duration=10.000000,"
          f"asetpts=PTS-STARTPTS[aout]",
          "-map", "0:v:0", "-map", "[aout]", "-c:v", "copy",
          "-c:a", "aac", "-b:a", "192k", "-ar", "48000", str(control)])
    control_samples, csr = _decode_mono(control, mixed_project["tmp"])
    for window in ((3.2, 4.4), (4.4, 5.8)):
        mix_level = _band_db(samples, sr, NARRATION_HZ, window)
        control_level = _band_db(control_samples, csr, NARRATION_HZ, window)
        assert abs(mix_level - control_level) <= 0.5, (
            f"narration band moved {mix_level - control_level:+.2f} dB in {window}")

    # Narration not truncated: burst tail still present at 5.6–5.95 s.
    tail = _band_db(samples, sr, NARRATION_HZ, (5.6, 5.95))
    silence = _band_db(samples, sr, NARRATION_HZ, (8.0, 9.0))
    assert tail > silence + 20

    # No clipping under the approved default fixture.
    assert np.abs(samples).max() <= 0.985


def test_music_trims_when_longer_than_timeline(tmp_path):
    (tmp_path / "assets").mkdir()
    _make_music(tmp_path / "assets" / "long.wav", 30.0)
    _project(tmp_path, music=Path("assets/long.wav"))
    video = tmp_path / "renders" / "out.mp4"
    video.parent.mkdir()
    _make_video(video, 6.0, narration=False)  # also covers narration-less graph
    result = _mix(tmp_path, video)
    assert result.success and result.data["ducking"] is False
    assert abs(VideoCompose._probe_stream_duration(video, "v:0") - 6.0) < 0.1
    adur = VideoCompose._probe_stream_duration(video, "a:0")
    assert adur is not None and adur <= 6.3 and adur >= 5.75  # trimmed to D


def test_ducking_disabled_keeps_music_steady(tmp_path):
    (tmp_path / "assets").mkdir()
    _make_music(tmp_path / "assets" / "bed.wav", 12.0)
    _project(tmp_path, music=Path("assets/bed.wav"), ducking_enabled=False,
             music_fade_in_seconds=0.0, music_fade_out_seconds=0.0)
    video = tmp_path / "renders" / "out.mp4"
    video.parent.mkdir()
    _make_video(video, 10.0, narration=True)
    assert _mix(tmp_path, video).success
    samples, sr = _decode_mono(video, tmp_path)
    pre = _band_db(samples, sr, MUSIC_HZ, (1.0, 2.6))
    during = _band_db(samples, sr, MUSIC_HZ, (3.4, 5.6))
    assert abs(pre - during) < 3.0  # no duck when disabled


# ---------------------------------------------------------------------------
# Production integration — the audible human-review sample
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def audio_sample():
    assert NARRATION_FIXTURE.is_file(), "local narration fixture missing"
    assets = PROJECT / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (PROJECT / "renders").mkdir(parents=True, exist_ok=True)
    (PROJECT / "project.json").write_text("{}", encoding="utf-8")

    # Structure the narration for easy judging by ear: 4 s of music alone,
    # the narrated line (ducked), then audible recovery to the end.
    padded = assets / "narration-padded.mp3"
    _run(["ffmpeg", "-y", "-v", "error", "-i", str(NARRATION_FIXTURE),
          "-af", "adelay=4000|4000,apad=pad_dur=1", "-c:a", "libmp3lame",
          "-q:a", "3", str(padded)])
    # Deterministic local music bed: soft A-major pad with slow movement.
    # The 3520 Hz shimmer sits above sustained voice energy so the duck can
    # be measured on the sample without the narration masking the band.
    _run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
          "aevalsrc=0.20*sin(220*2*PI*t)+0.15*sin(277.18*2*PI*t)"
          "+0.13*sin(329.63*2*PI*t)+0.07*sin(440*2*PI*t)"
          "+0.06*sin(3520*2*PI*t):s=48000:d=9",
          "-af", "tremolo=f=0.4:d=0.3,volume=1.2",
          "-c:a", "pcm_s16le", str(assets / "music-bed.wav")])

    import base64
    narration_uri = "data:audio/mpeg;base64," + base64.b64encode(
        padded.read_bytes()).decode("ascii")

    from lib.visual_settings import VisualSettings
    VisualSettings(visual_preset="cinematic_ministry",
                   ministry_name="Be Still & Know Ministries",
                   particle_intensity=0.3, warm_light_intensity=0.2).save(PROJECT)
    MusicSettings(music_path="assets/music-bed.wav").save(PROJECT)

    still = assets / "still.jpg"
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (1920, 1080), (52, 68, 100))
    draw = ImageDraw.Draw(img)
    for k in range(4):
        draw.ellipse((260 * k + 180, 200 + 90 * k, 260 * k + 760, 700 + 90 * k),
                     fill=(62 + 12 * k, 80 + 10 * k, 116 + 8 * k))
    img.save(still, quality=88)

    output = PROJECT / "renders" / "cinematic-ministry-audio-sample.mp4"
    result = VideoCompose().execute({
        "operation": "render",
        "edit_decisions": {
            "render_runtime": "remotion",
            "renderer_family": "explainer-data",
            "cuts": [
                {"id": "c1", "type": None,
                 "source": f"file:///{still.as_posix()}",
                 "in_seconds": 0.0, "out_seconds": 8.0},  # 3B1 parallax still
                {"id": "c2", "type": "text_card", "source": "",
                 "text": "“Faith rises when the heart agrees.”",
                 "reference": "Hebrews 11:1",
                 "in_seconds": 8.0, "out_seconds": 15.0},
            ],
            "audio": {"narration": {"src": narration_uri}},
        },
        "asset_manifest": {"assets": []},
        "output_path": str(output),
        "remotion_timeout_ms": 180000,
    })
    assert result.success, f"production render failed: {result.error}"
    return {"output": output, "result": result}


def test_sample_production_render_mixed_music(audio_sample):
    data = audio_sample["result"].data
    assert data["background_music"]["music"] == "music-bed.wav"
    assert data["background_music"]["ducking"] is True
    vdur = VideoCompose._probe_stream_duration(audio_sample["output"], "v:0") \
        or VideoCompose._probe_format_duration(audio_sample["output"])
    assert abs(vdur - 16.0) < 0.2  # timeline 15 s + existing 1 s tail


def _rms_dbfs(samples, sr, window):
    seg = samples[int(window[0] * sr):int(window[1] * sr)]
    return 10 * np.log10(np.mean(seg ** 2) + 1e-12)


def _band_floor_db(samples, sr, freq, window, bandwidth=60.0, slice_s=0.25):
    """25th-percentile of short-window band levels — reads the steady music
    tone between bursty speech syllables rather than averaging speech in."""
    levels, t = [], window[0]
    while t + slice_s <= window[1]:
        levels.append(_band_db(samples, sr, freq, (t, t + slice_s), bandwidth))
        t += slice_s
    return float(np.percentile(levels, 25))


def test_sample_audibility_duck_and_recovery(audio_sample, tmp_path):
    """Perceptual-level checks on the real-voice sample.

    Opening audibility uses full-band RMS dBFS (a close proxy for LUFS on
    this tonal bed; the approved -27..-23 LUFS target maps to roughly
    -30..-20 dBFS RMS with margin). During-speech presence and duck depth
    use the 3520 Hz shimmer's lower-quartile floor — between speech bursts
    the band falls to the ducked tone. The strict frequency-isolated duck
    proof remains in the synthetic test above.
    """
    samples, sr = _decode_mono(audio_sample["output"], tmp_path)

    # 1. Music-only opening is meaningfully audible yet restrained.
    opening = _rms_dbfs(samples, sr, (1.0, 3.4))
    assert -30.0 <= opening <= -20.0, f"opening music at {opening:.1f} dBFS RMS"

    # 2. Duck depth via the shimmer floor: present, ducked, not vanished.
    pre_tone = _band_floor_db(samples, sr, 3520.0, (1.0, 3.4))
    speech_tone = _band_floor_db(samples, sr, 3520.0, (5.0, 8.6))
    duck = pre_tone - speech_tone
    assert 6.0 <= duck <= 16.0, f"duck depth {duck:.1f} dB outside 6-16 dB"

    # 3. Voice-free release tail confirms the duck engaged and recovers.
    pre = _band_db(samples, sr, 220.0, (1.0, 3.4), bandwidth=40.0)
    tail = _band_db(samples, sr, 220.0, (9.42, 9.85), bandwidth=40.0)
    full = _band_db(samples, sr, 220.0, (12.0, 15.0), bandwidth=40.0)
    assert full - tail >= 3.0, f"no release ramp ({full - tail:.1f} dB)"
    assert abs(pre - full) <= 1.0, (
        f"music recovered {pre - full:+.1f} dB off its pre-speech level")

    # 4. True peak stays below -1 dBFS on the approved default fixture.
    assert np.abs(samples).max() <= 10 ** (-1.0 / 20.0)
