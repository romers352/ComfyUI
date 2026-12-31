"""Noise reduction: the noise goes down, the voice stays, and the copy fits exactly where the original was."""
import wave

import av
import numpy as np
import pytest

from video_studio import cleaning, project

RATE = 48000


def sound(seconds, noise=0.02, channels=1, rate=RATE, seed=1):
    """Half a second of a tone with overtones, half a second of pause, and so on, over a hiss."""
    at = np.arange(int(seconds * rate)) / rate
    voice = sum(0.2 / n * np.sin(2 * np.pi * 220 * n * at) for n in range(1, 5)) * (at % 1 < 0.5)
    return np.stack([voice * (0.5 if channel else 1) for channel in range(channels)]).astype(np.float32) + np.random.default_rng(seed).normal(0, noise, (channels, len(at))).astype(np.float32)


def write(path, samples, codec="pcm_f32le", rate=RATE, layout=None, format="wav"):
    layout = layout or {1: "mono", 2: "stereo", 6: "5.1"}[samples.shape[0]]
    with av.open(str(path), "w", format=format) as out:
        stream = out.add_stream(codec, rate=rate, layout=layout)
        for start in range(0, samples.shape[1], 48000):
            frame = av.AudioFrame.from_ndarray(np.ascontiguousarray(samples[:, start:start + 48000].T.reshape(1, -1)), format="flt", layout=layout)
            frame.sample_rate, frame.pts = rate, start
            out.mux(stream.encode(frame))
        out.mux(stream.encode(None))
    return str(path)


def read(path):
    with av.open(str(path)) as container:
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="fltp", layout=stream.layout, rate=stream.rate)
        parts = [part.to_ndarray() for frame in [*container.decode(stream), None] for part in resampler.resample(frame)]
        return np.concatenate(parts, 1), stream.rate


def level(samples):
    return 20 * np.log10(np.sqrt((samples ** 2).mean()) + 1e-12)


def pauses(samples, rate=RATE):
    at = np.arange(samples.shape[1]) / rate % 1
    return samples[:, (at > 0.65) & (at < 0.85)]


def voices(samples, rate=RATE):
    at = np.arange(samples.shape[1]) / rate % 1
    return samples[:, (at > 0.15) & (at < 0.35)]


@pytest.mark.parametrize("amount, least, most", [("light", 5, 10), ("medium", 11, 18), ("strong", 18, 32)])
def test_the_noise_goes_down_and_the_voice_stays(tmp_path, amount, least, most):
    before = sound(6)
    cleaning.clean(write(tmp_path / "a.wav", before), amount, str(tmp_path / "b.flac"))
    after, _ = read(tmp_path / "b.flac")
    assert least < level(pauses(before)) - level(pauses(after)) < most
    assert abs(level(voices(before)) - level(voices(after))) < 1
    clear = sound(6, noise=0)
    assert np.corrcoef(voices(clear)[0], voices(after)[0])[0, 1] > np.corrcoef(voices(clear)[0], voices(before)[0])[0, 1]  # at the same moment, not beside it


@pytest.mark.parametrize("channels, rate", [(1, 8000), (2, 44100), (6, 48000), (1, 96000)])
def test_length_channels_and_rate_stay(tmp_path, channels, rate):
    before = sound(1.2345, channels=channels, rate=rate)
    cleaning.clean(write(tmp_path / "a.wav", before, rate=rate), "medium", str(tmp_path / "new folder/b.flac"))
    after, found = read(tmp_path / "new folder/b.flac")
    assert after.shape == before.shape and found == rate
    assert project.media_info(str(tmp_path / "new folder/b.flac"))["audioChannels"] == channels


@pytest.mark.parametrize("length", [1, 2, 511, 512, 2047, 2048, 2049, 8191, 8192, 8193, 40000, 65536, 65537])
def test_any_length_comes_out_whole_where_two_pieces_meet_too(tmp_path, monkeypatch, length):
    source = write(tmp_path / "a.wav", sound(2)[:, :length])
    cleaning.clean(source, "medium", str(tmp_path / "whole.flac"))
    monkeypatch.setattr(cleaning, "BLOCK", 16 * cleaning.HOP)
    cleaning.clean(source, "medium", str(tmp_path / "pieces.flac"))
    whole, pieces = read(tmp_path / "whole.flac")[0], read(tmp_path / "pieces.flac")[0]
    assert whole.shape == pieces.shape == (1, length)
    if length > cleaning.BLOCK:  # the noise is measured in other places, so it is alike, not equal
        steps = np.abs(np.diff(pieces - whole)).max()
        assert np.abs(pieces - whole).max() < 0.05 and steps < 0.05


def test_silence_stays_silent_and_a_clean_sound_stays_as_it_is(tmp_path):
    cleaning.clean(write(tmp_path / "a.wav", np.zeros((2, 30000), np.float32)), "strong", str(tmp_path / "silent.flac"))
    assert not read(tmp_path / "silent.flac")[0].any()
    before = sound(3, noise=0)
    cleaning.clean(write(tmp_path / "b.wav", before), "strong", str(tmp_path / "clean.flac"))
    assert np.abs(voices(read(tmp_path / "clean.flac")[0]) - voices(before)).max() < 0.02


def test_noise_is_found_behind_silence_at_the_start_and_the_end(tmp_path):
    before = np.concatenate([np.zeros((1, 3 * RATE), np.float32), sound(4), np.zeros((1, 3 * RATE), np.float32)], 1)
    cleaning.clean(write(tmp_path / "a.wav", before), "medium", str(tmp_path / "b.flac"))
    after, _ = read(tmp_path / "b.flac")
    middle = slice(3 * RATE, 7 * RATE)
    assert level(pauses(before[:, middle])) - level(pauses(after[:, middle])) > 11


def test_a_sound_in_a_video_stays_in_time(tmp_path):
    """AAC begins with a little silence of its own that players leave out; the copy has to begin where the player begins."""
    before = sound(4, noise=0.005)
    source = write(tmp_path / "a.mp4", before, codec="aac", format="mp4")
    cleaning.clean(source, "light", str(tmp_path / "b.flac"))
    after = read(tmp_path / "b.flac")[0][0]
    part, wide = before[0, 48000:72000], after[48000 - 3000:72000 + 3000]
    shift = int(np.correlate(wide, part, "valid").argmax()) - 3000
    assert abs(shift) < 100  # two thousandths of a second


def test_what_has_no_sound_is_refused_and_leaves_nothing_behind(tmp_path):
    with av.open(str(tmp_path / "a.mp4"), "w") as out:
        video = out.add_stream("h264", rate=10)
        video.width, video.height, video.pix_fmt = 64, 64, "yuv420p"
        for _ in range(5):
            out.mux(video.encode(av.VideoFrame.from_ndarray(np.zeros((64, 64, 3), np.uint8), format="rgb24")))
        out.mux(video.encode(None))
    with wave.open(str(tmp_path / "empty.wav"), "wb") as out:
        out.setparams((1, 2, 8000, 0, "NONE", ""))
    for name in ("a.mp4", "empty.wav"):
        with pytest.raises(ValueError, match="no sound"):
            cleaning.clean(str(tmp_path / name), "light", str(tmp_path / "out/b.flac"))
    assert not list((tmp_path / "out").glob("*") if (tmp_path / "out").exists() else [])
