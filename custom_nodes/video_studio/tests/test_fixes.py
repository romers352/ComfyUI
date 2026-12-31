"""One test for each bug that was found by trying to break the add-on and that no other test file covers."""
import asyncio
import json
import os
import random
import threading
from fractions import Fraction
from types import SimpleNamespace

import av
import folder_paths
import numpy as np
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from server import PromptServer

if getattr(PromptServer, "instance", None) is None:
    PromptServer.instance = SimpleNamespace(routes=web.RouteTableDef(), number=0)

import comfy.model_management
from test_export import jpeg, wav
from video_studio import autoedit, director, editor_routes, encode, models, nodes, plan, project, render, speech
from video_studio.nodes import VideoStudioClipTool

SMALL = (48, 64, 3)


@pytest.fixture
def folders(tmp_path, monkeypatch):
    for kind in ("output", "input", "temp"):
        (tmp_path / kind / "video_studio").mkdir(parents=True)
        monkeypatch.setattr(folder_paths, f"{kind}_directory", str(tmp_path / kind))
    return tmp_path


def film(path, times, flash, beep=None, sound_from=0.0, seconds=None):
    """Black pictures at the given times, white from `flash` for 0.1 s, and a beep of 0.1 s in a sound that begins at `sound_from`."""
    with av.open(str(path), "w") as out:
        video = out.add_stream("h264", rate=600, options={"bf": "0", "g": "10"})  # 600 steps a second hold 30 and 10 pictures a second exactly
        video.width, video.height, video.pix_fmt = 64, 48, "yuv420p"
        audio = beep is not None and out.add_stream("aac", rate=48000, layout="stereo")
        for at in times:
            frame = av.VideoFrame.from_ndarray(np.full(SMALL, 255 if flash - 1e-6 <= at < flash + 0.1 else 0, np.uint8), format="rgb24")
            frame.pts, frame.time_base = round(at * 600), Fraction(1, 600)
            out.mux(video.encode(frame))
        out.mux(video.encode())
        if audio:
            begin, samples = round(sound_from * 48000), np.zeros((2, round((seconds - sound_from) * 48000)), np.float32)
            at = round(beep * 48000) - begin
            samples[:, at:at + 4800] = 0.5 * np.sin(np.arange(4800) * 0.2)
            for first in range(0, samples.shape[1], 1024):
                frame = av.AudioFrame.from_ndarray(np.ascontiguousarray(samples[:, first:first + 1024]), format="fltp", layout="stereo")
                frame.sample_rate, frame.pts, frame.time_base = 48000, begin + first, Fraction(1, 48000)
                out.mux(audio.encode(frame))
            out.mux(audio.encode())


def flash_and_beep(path):
    with av.open(str(path)) as file:
        frames = [(frame.time, frame.to_ndarray(format="gray").mean()) for frame in file.decode(video=0)]
    sound = render.read_audio(str(path), 0, 10)
    white = [at for at, light in frames if light > 120]
    return (white or [None])[0], int(np.argmax(np.abs(sound[0]) > 0.1)) / 48000 if sound is not None else None, len(frames), frames[-1][0]


def improve(folders, monkeypatch, start=0, seconds=0, tool="upscale", work=lambda images: images):
    monkeypatch.setattr(VideoStudioClipTool, f"_{tool}", classmethod(lambda cls: work))
    made = VideoStudioClipTool.execute("video_studio/a.mp4 [input]", tool, start, seconds).args[0]
    return folder_paths.get_annotated_filepath(made)


# ---------- clip tools and sound ----------

UNEVEN = [i / 30 for i in range(30)] + [1 + i / 10 for i in range(11)]  # 30 pictures a second, then 10; the last one begins at 2 s


@pytest.mark.parametrize("start, seconds, flash", [(0, 2, 1.0), (0.5, 1, 0.5), (1, 1, 0.0)])
def test_clip_tools_keep_the_time_of_uneven_videos(folders, monkeypatch, start, seconds, flash):
    film(folders / "input/video_studio/a.mp4", UNEVEN, 1.0, beep=1.0, seconds=2)
    light, beep, count, last = flash_and_beep(improve(folders, monkeypatch, start, seconds))
    assert light == pytest.approx(flash, abs=0.05) and beep == pytest.approx(flash, abs=0.05)
    assert last + 1 / 30 == pytest.approx(seconds, abs=0.08) and count == pytest.approx(seconds * 30, abs=2)


def test_a_still_passage_without_new_pictures_can_be_improved(folders, monkeypatch):
    film(folders / "input/video_studio/a.mp4", [0, 0.1, 0.2, 5, 5.1, 5.2], 0.2)
    light, _, count, _ = flash_and_beep(improve(folders, monkeypatch, 1, 2))
    assert light == 0 and count > 1  # the last picture before it stays on the screen


def test_sharper_works_on_one_picture_at_a_time_and_the_others_on_a_few(folders, monkeypatch):  # 4 times as large needs a lot of memory
    film(folders / "input/video_studio/a.mp4", [i / 30 for i in range(20)], 0.1)
    for tool, most in (("upscale", 1), ("smooth", 8)):
        sizes = []
        improve(folders, monkeypatch, tool=tool, work=lambda images: sizes.append(len(images)) or images)
        assert max(sizes) == most and sum(sizes) == 20


@pytest.mark.parametrize("late", [0.0, 0.3, 1.0])
def test_sound_that_starts_later_than_the_picture_stays_late(folders, late):
    path = folders / "a.mp4"
    film(path, [i / 30 for i in range(60)], 1.2, beep=1.2, sound_from=late, seconds=2)
    light, beep, _, _ = flash_and_beep(path)
    assert light == pytest.approx(1.2, abs=0.04) and beep == pytest.approx(1.2, abs=0.04)


def test_a_cut_film_whose_sound_begins_first(folders, monkeypatch):  # as "ffmpeg -ss -c copy" makes it: players count from the sound
    path = folders / "input/video_studio/a.mp4"
    film(path, [1 + i / 30 for i in range(120)], 2.0, beep=2.0, seconds=5)
    assert int(np.argmax(np.abs(render.read_audio(str(path), 0, 5)[0]) > 0.1)) / 48000 == pytest.approx(2.0, abs=0.04)
    light, beep, _, _ = flash_and_beep(improve(folders, monkeypatch, 1.5, 1.5))
    assert light == pytest.approx(0.5, abs=0.04) and beep == pytest.approx(0.5, abs=0.04)


def test_sound_that_goes_on_after_the_last_picture_is_kept(folders, monkeypatch):  # a recording of a still screen
    path = folders / "input/video_studio/a.mp4"
    film(path, [i / 30 for i in range(60)], 0.5, beep=8.0, seconds=10)
    assert render.media_info(str(path))["duration"] == pytest.approx(10, abs=0.05)
    made = improve(folders, monkeypatch)
    _, beep, _, last = flash_and_beep(made)
    assert beep == pytest.approx(8.0, abs=0.05) and last == pytest.approx(10, abs=0.1)


@pytest.mark.parametrize("fps, wobble", [(30, 0.0015), (30, 0.003), (60, 0.002)])
def test_no_picture_is_lost_when_their_times_are_not_exact(folders, fps, wobble):
    rng, path = random.Random(3), folders / "input/video_studio/a.mp4"
    with av.open(str(path), "w") as out:
        video = out.add_stream("h264", rate=1000, options={"bf": "0", "g": "10", "crf": "1"})
        video.width, video.height, video.pix_fmt = 64, 48, "yuv420p"
        for i in range(120):
            frame = av.VideoFrame.from_ndarray(np.full(SMALL, 5 + i % 40 * 6, np.uint8), format="rgb24")
            frame.pts, frame.time_base = round(1000 * (i / fps + (i > 0) * rng.uniform(-wobble, wobble))), Fraction(1, 1000)
            out.mux(video.encode(frame))
        out.mux(video.encode())
    found = [round((picture.mean() - 5) / 6) for picture in nodes._frames(str(path), 0, 120 / fps, fps)]
    assert found == [i % 40 for i in range(120)]


STILL = [i / 25 for i in range(50)] + [4 + i / 25 for i in range(50)]  # nothing moves for two seconds in the middle


@pytest.mark.parametrize("average, base, times, fps", [
    (None, 1000, [i / 50 for i in range(120)], 50), (None, 1000, [i / 144 for i in range(200)], 60), (None, 1000, [0.5], 24), (None, 1000, [], 24), (None, 1000, STILL, 25), (17, 30000, STILL, 25), (1000, 30, STILL, 25),
    (18, 30, STILL, 30), (24, 24, STILL, 24), (120, 120, STILL, 120), (119.5, 120, STILL, 119.5),
])
def test_the_rate_is_enough_for_the_quick_parts(average, base, times, fps):  # recordings made in a browser do not say it, or not truly
    packets = [SimpleNamespace(pts=round(at * 1000), time_base=Fraction(1, 1000)) for at in times] + [SimpleNamespace(pts=None, time_base=None)]
    assert nodes._rate(SimpleNamespace(demux=lambda stream: packets), SimpleNamespace(average_rate=average, base_rate=base)) == pytest.approx(fps, rel=0.01)


def test_a_quick_moment_in_a_slow_recording_keeps_its_pictures(folders, monkeypatch):  # typing, then a scroll
    path, slow = folders / "input/video_studio/a.mp4", [i / 7 for i in range(70)]
    times = slow + [10 + i / 30 for i in range(30)] + [11 + at for at in slow]
    film(path, times, 10.5)
    light, _, count, _ = flash_and_beep(improve(folders, monkeypatch, 10, 1))
    assert light == pytest.approx(0.5, abs=0.04) and count == pytest.approx(30, abs=2)
    packets = [SimpleNamespace(pts=round(1000 * at), time_base=Fraction(1, 1000)) for at in times]
    container, stream = SimpleNamespace(demux=lambda stream: packets), SimpleNamespace(average_rate=7.17, base_rate=7.17)
    assert nodes._rate(container, stream) == nodes._rate(container, stream, 10, 11) == pytest.approx(30, rel=0.05)
    assert nodes._rate(container, stream, 0, 5) == 7.17  # nothing quick in this part


def test_wobbly_times_do_not_raise_the_rate(folders):  # it would only show pictures twice
    rng = random.Random(5)
    packets = [SimpleNamespace(pts=round(1000 * i / 30 + rng.uniform(-9, 9)), time_base=Fraction(1, 1000)) for i in range(300)]
    assert nodes._rate(SimpleNamespace(demux=lambda stream: packets), SimpleNamespace(average_rate=None, base_rate=1000)) == pytest.approx(30, rel=0.08)


def recording(path, times, see_through=False):
    """As browsers record: marked as see-through, mostly without being it, and without length and rate."""
    with av.open(str(path), "w", format="webm", options={"live": "1"}) as out:
        video = out.add_stream("libvpx-vp9", rate=1000, options={"deadline": "realtime", "cpu-used": "8", "g": "10", "auto-alt-ref": "0"})
        video.width, video.height, video.pix_fmt = 64, 48, "yuva420p"

        def write(packets):
            for packet in packets:
                bare = av.Packet(bytes(packet))
                bare.pts, bare.dts, bare.time_base, bare.stream, bare.is_keyframe = packet.pts, packet.dts, packet.time_base, video, packet.is_keyframe
                out.mux(packet if see_through else bare)
        for at in times:
            frame = av.VideoFrame.from_ndarray(np.full((48, 64, 4), 90, np.uint8), format="rgba")
            frame.pts, frame.time_base = round(at * 1000), Fraction(1, 1000)
            write(video.encode(frame))
        write(video.encode())


def test_a_recording_made_in_a_browser_can_be_improved(folders, monkeypatch):
    path = folders / "input/video_studio/a.mp4"  # the tools look at what is in a file, not at its name
    recording(path, STILL)
    with av.open(str(path)) as file:
        assert file.streams.video[0].metadata["alpha_mode"] == "1" and not file.duration
    assert render.media_info(str(path))["duration"] == pytest.approx(5.96, abs=0.05)
    _, _, count, last = flash_and_beep(improve(folders, monkeypatch))
    assert count == pytest.approx(149, abs=2) and last == pytest.approx(5.92, abs=0.05)
    recording(path, STILL, see_through=True)
    with pytest.raises(ValueError, match="see-through"):
        improve(folders, monkeypatch)


def test_picture_and_sound_that_both_begin_late(folders, monkeypatch):  # browsers count such a file from 0
    path = folders / "input/video_studio/a.mp4"
    film(path, [2 + i / 30 for i in range(150)], 3.0, beep=3.0, sound_from=1.5, seconds=7)
    assert render.media_info(str(path))["duration"] == pytest.approx(7, abs=0.05)
    light, beep, _, _ = flash_and_beep(improve(folders, monkeypatch, 2.5, 1))
    assert light == pytest.approx(0.5, abs=0.04) and beep == pytest.approx(0.5, abs=0.04)


PLAIN = {"in": 0, "fit": "contain", "color": {"brightness": 1, "contrast": 1, "saturation": 1, "temperature": 0}}


@pytest.mark.parametrize("extension", ["mp4", "mkv"])  # MKV and WebM round the times of the pictures to 1 ms
@pytest.mark.parametrize("fps", [24, 30, 60])
def test_the_renderer_shows_every_picture_once(folders, extension, fps):
    path = folders / f"a.{extension}"
    with av.open(str(path), "w") as out:
        video = out.add_stream("h264", rate=fps, options={"crf": "1"})
        video.width, video.height, video.pix_fmt = 64, 48, "yuv420p"
        for i in range(120):
            out.mux(video.encode(av.VideoFrame.from_ndarray(np.full(SMALL, 5 + i % 40 * 6, np.uint8), format="rgb24")))
        out.mux(video.encode())
    source = render.FrameSource(str(path), PLAIN, 64, 48, "cpu")
    found = [round((source.frame_at(i / fps).mean().item() * 255 - 5) / 6) for i in range(120)]
    source.close()
    assert found == [i % 40 for i in range(120)]


@pytest.mark.parametrize("size, matrix", [((1280, 720), "ITU709"), ((720, 1280), "ITU709"), ((854, 480), "ITU601")])
def test_colours_that_a_file_does_not_describe(size, matrix):  # browsers expect those of HD from 720 lines on
    colour = (200, 60, 30)
    frame = av.VideoFrame.from_ndarray(np.full((size[1], size[0], 3), colour, np.uint8), format="rgb24").reformat(format="yuv420p", dst_colorspace=matrix)
    frame.colorspace = 2
    assert np.abs(render.rgb_bytes(frame)[100, 100].astype(int) - colour).max() <= 3


def test_pixels_that_are_not_square(folders, monkeypatch):  # camcorders and DVDs
    path = folders / "input/video_studio/a.mp4"
    with av.open(str(path), "w") as out:
        video = out.add_stream("h264", rate=30)
        video.width, video.height, video.pix_fmt = 64, 48, "yuv420p"
        video.codec_context.sample_aspect_ratio = Fraction(3, 2)
        for _ in range(10):
            out.mux(video.encode(av.VideoFrame.from_ndarray(np.full(SMALL, 255, np.uint8), format="rgb24")))
        out.mux(video.encode())
    info = project.media_info(str(path))
    assert (info["width"], info["height"]) == (96, 48)
    source = render.FrameSource(str(path), PLAIN, 96, 48, "cpu")
    assert source.frame_at(0).min() > 0.9  # no black bars
    source.close()
    with av.open(improve(folders, monkeypatch)) as made:
        assert (made.streams.video[0].width, made.streams.video[0].height) == (96, 48)


# HDR values and what Chrome and Edge draw for them on a canvas, measured on 2026-12-27
HDR = {18: [((0.2,) * 3, (30, 30, 30)), ((0.4,) * 3, (76, 76, 76)), ((0.6,) * 3, (126, 126, 126)), ((0.75,) * 3, (187, 187, 187)), ((0.9,) * 3, (233, 233, 233)), ((0.6, 0.3, 0.3), (140, 44, 54)), ((0.3, 0.3, 0.6), (46, 54, 114)), ((0.5, 0.4, 0.35), (105, 75, 65))],
       16: [((0.25,) * 3, (29, 29, 29)), ((0.5,) * 3, (130, 130, 130)), ((0.65,) * 3, (221, 221, 221)), ((0.9,) * 3, (255, 255, 255)), ((0.5, 0.4, 0.35), (150, 71, 53))]}


@pytest.mark.parametrize("curve, colour, shown", [(curve, *pair) for curve, pairs in HDR.items() for pair in pairs])
def test_hdr_looks_as_in_the_browser(curve, colour, shown):  # phones record it
    red, green, blue = colour
    light = 0.2627 * red + 0.6780 * green + 0.0593 * blue
    frame = av.VideoFrame(64, 48, "yuv420p10le")
    for plane, value in zip(frame.planes, (64 + 876 * light, 512 + 896 * (blue - light) / 1.8814, 512 + 896 * (red - light) / 1.4746)):
        plane.update(np.full(plane.buffer_size // 2, round(value), np.uint16).tobytes())
    frame.color_trc, frame.colorspace, frame.color_primaries, frame.color_range = curve, 9, 9, 1
    pixels = render.rgb_bytes(frame)
    assert pixels.shape == SMALL and np.abs(pixels[24, 32].astype(int) - shown).max() <= 6


# ---------- the assistant and the beat ----------

@pytest.mark.parametrize("kind, starts", [("none", [0, 4, 8, 12]), ("fade", [0, 4, 8, 12]), ("dissolve", [0, 3.5, 7, 10.5])])
def test_captions_begin_with_their_shots(kind, starts):
    shots = director.clean_project({"shots": [{"id": str(i), "start": i * 4, "duration": 4} for i in range(4)]})
    reply = {"shots": [{"clip": i + 1, "transition": kind, "caption": f"Number {i}"} for i in range(4)]}
    made = director.auto(json.dumps(reply), shots, False, False)["ops"]
    titles = [op for op in made if op["op"] == "title"]
    assert [op["start"] for op in titles] == starts and [op["over"] for op in titles] == ["0", "1", "2", "3"]


def test_cuts_stay_on_the_beat_after_free_time_between_shots():
    beats, overlaps, at = [i * 0.8 - 1.7 for i in range(100)], [0, -0.7, 0.5, -1.3], 0  # the music began before the first shot
    made = autoedit.cut_lengths([5.0] * 4, overlaps, beats, [1] * 4)
    for length, shared in zip(made[:-1], overlaps[1:]):
        assert min(abs(at + length - max(0, shared) / 2 - beat) for beat in beats) < 1e-6
        at += length - shared


@pytest.mark.parametrize("bpm, fps, overlap", [(100, 24, 0.5), (100, 16, 0.5), (128, 30, 0), (97, 23.976, 0.5)])
def test_cuts_do_not_drift_from_the_beat(bpm, fps, overlap):
    beats, count = [i * 60 / bpm for i in range(1000)], 40
    overlaps, at = [0] + [overlap] * (count - 1), 0
    made = autoedit.cut_lengths([5.0] * count, overlaps, beats, [1] * count, fps)
    for length in made[:-1]:
        assert length * fps == pytest.approx(round(length * fps), abs=1e-6) and length <= 5
        at += length - overlap
        change = at + overlap / 2
        assert min(abs(change - beat) for beat in beats) <= 0.5 / fps + 1e-6


def test_a_reply_item_that_is_no_object_is_noted_not_lost():
    assert plan.read_reply('{"ops": [5, {"op": "run"}]}', "ops", "op")["ops"] == [{}, {"op": "run"}]


# ---------- speech ----------

@pytest.mark.parametrize("text, words", [
    ("The 21st century", "The twenty-first century"), ("on the 12th, 20th and 100th day", "on the twelfth, twentieth and one hundredth day"), ("In the 1990s and 2000s", "In the nineteen nineties and two thousands"),
    ("$5 million", "five million dollars"), ("20 € or 5£", "twenty euros or five pounds"), ("a 3D film, MP4", "a three D film, MP four"), ("20°C", "twenty degrees Celsius"),
    ("In 2026, 2,026 people", "In twenty twenty-six, two thousand twenty-six people"), ("10-20 cats, well-known", "ten-twenty cats, well-known"), ("\u22123", "minus three"), ("-$5", "minus five dollars"),
    ("We raised $5M, then $1.5B", "We raised five million dollars, then one point five billion dollars"), ("$10k or $2bn", "ten thousand dollars or two billion dollars"),
    ("US$5", "US five dollars"), ("90s music", "nineties music"), ("$5 more", "five dollars more"), ("$3 Billion", "three billion dollars"),
])
def test_numbers_are_read_like_a_person_would(text, words):
    assert speech.spoken(text) == words


def test_long_files_are_heard_in_pieces_that_do_not_split_words():
    rng = np.random.default_rng(1)
    for seconds in (0, 1, 29.9, 30, 30.1, 95):
        samples = rng.uniform(-0.5, 0.5, int(seconds * speech.RATE)).astype(np.float32)
        pauses = [at for at in (23.4, 50.2, 74.0) if at + 0.6 < seconds]
        for at in pauses:
            samples[int(at * speech.RATE):int((at + 0.6) * speech.RATE)] = 0
        pieces = list(speech.quiet_pieces(samples))
        assert [at for at, _ in pieces] == [0, *np.cumsum([len(piece) for _, piece in pieces])[:-1]]
        assert np.array_equal(np.concatenate([piece for _, piece in pieces]), samples) and all(len(piece) <= 30 * speech.RATE for _, piece in pieces)
        assert len(pieces) == (len(pauses) + 1 if seconds > 30 else 1)
        for (at, _), pause in zip(pieces[1:], pauses):
            assert pause <= at / speech.RATE <= pause + 0.6


@pytest.fixture
def whisper(monkeypatch):
    """Whisper replaced by one that hears a word one second into every piece."""
    heard = []

    def listen(sound, **options):
        heard.append(len(sound["raw"]) / speech.RATE)
        return {"chunks": [{"text": " word", "timestamp": (1.0, 1.5)}]}
    monkeypatch.setattr(speech, "_load", lambda loader, repo, **options: SimpleNamespace(tokenizer=None, feature_extractor=None, to=lambda device: SimpleNamespace(eval=lambda: None)))
    monkeypatch.setattr(speech.transformers, "pipeline", lambda *args, **options: listen)
    monkeypatch.setattr(comfy.model_management, "free_memory", lambda *args: None)
    return heard


def test_words_of_later_pieces_get_their_place_in_the_file(monkeypatch, whisper):
    sound = np.random.default_rng(2).uniform(-0.5, 0.5, (2, 70 * 48000)).astype(np.float32)
    sound[:, 24 * 48000:round(24.6 * 48000)] = 0
    monkeypatch.setattr(speech, "read_audio", lambda path, start, end: sound)
    words = speech.transcribe("a.wav", 5, 70, language="en")["words"]
    assert len(whisper) == len(words) >= 3 and max(whisper) <= 30 and sum(whisper) == pytest.approx(70)
    assert words[0] == ["word", 6.0, 6.5] and words[1][1] == pytest.approx(5 + 24.3 + 1, abs=0.31)


def test_stop_ends_listening_between_two_pieces(monkeypatch, whisper):
    monkeypatch.setattr(speech, "read_audio", lambda path, start, end: np.full((2, 95 * 48000), 0.3, np.float32))
    turns = iter([None, comfy.model_management.InterruptProcessingException()])

    def check():
        if problem := next(turns):
            raise problem
    monkeypatch.setattr(comfy.model_management, "throw_exception_if_processing_interrupted", check)
    with pytest.raises(comfy.model_management.InterruptProcessingException):
        speech.transcribe("a.wav", 0, 95, language="en")
    assert len(whisper) == 1


# ---------- models ----------

def test_the_voice_has_the_tokenizer_file_that_transformers_asks_for():
    assert "tokenizer.5.0.0.json" in [path for _, repo, path in models.TOOL_FILES["voice"] if repo == models.VOICE]


def test_a_model_folder_on_another_disk(tmp_path, monkeypatch):
    import huggingface_hub

    def fetch(repo, path, local_dir):
        os.makedirs(local_dir, exist_ok=True)
        with open(os.path.join(local_dir, "x"), "wb") as file:
            file.write(b"model")
        return file.name

    def rename(old, new, real=os.rename):
        if os.path.dirname(old) != os.path.dirname(new):
            raise OSError(18, "Invalid cross-device link")
        real(old, new)
    monkeypatch.setattr(huggingface_hub, "hf_hub_download", fetch)
    monkeypatch.setattr(folder_paths, "models_dir", str(tmp_path / "first"))
    monkeypatch.setattr(folder_paths, "get_folder_paths", lambda kind: [str(tmp_path / "second")])
    monkeypatch.setattr(models, "missing", lambda what, music=False: [models.TOOL_FILES["upscale"][0]])
    monkeypatch.setattr(os, "rename", rename)
    monkeypatch.setattr(os, "replace", lambda old, new, real=os.replace: rename(old, new, real))
    assert models.download("upscale") == 1
    assert [path.name for path in (tmp_path / "second").iterdir()] == ["RealESRGAN_x4plus.safetensors"] and not (tmp_path / "first/.video_studio_download/x").exists()


# ---------- the web API ----------

def api(work):
    async def run():
        app = web.Application()
        app.add_routes(PromptServer.instance.routes)
        async with TestClient(TestServer(app)) as client:
            return await work(client)
    return asyncio.run(run())


async def finished(client, path, body):
    answer = await (await client.post(f"/video_studio/{path}", json=body)).json()
    while True:
        reply = await client.get(f"/video_studio/job/{answer['job']}")
        found = await reply.json()
        if "job" not in found:
            return reply.status, found
        await asyncio.sleep(0.05)


def test_an_export_that_is_ended_twice_is_one_video(folders, monkeypatch):  # the answer to the first try can get lost
    ends = []

    class Session:
        path = str(folders / "output/video_studio/x.mp4")
        finish, close = lambda self: ends.append(1), lambda self: None
    monkeypatch.setitem(editor_routes.exports, "abc", Session())

    async def work(client):
        return [await finished(client, "export/end", {"id": key}) for key in ("abc", "abc", "other")]
    first, second, other = api(work)
    assert first == second == (200, {"file": "x.mp4", "src": "/api/video_studio/media/output/video_studio/x.mp4"}) and ends == [1]
    assert other[0] == 400 and other[1]["error"]


def test_an_export_cancelled_at_the_end_leaves_no_video(folders, monkeypatch):
    folder, going = folders / "output/video_studio", threading.Event()
    before = set(folder.iterdir())
    export = encode.Export(str(folder / "x.mp4"), 10, 18, False)
    export.add_pictures(0, jpeg(50) * 3)
    real = export.writer.output

    class Slow:
        mux = real.mux

        def close(self):
            going.wait(10)
            real.close()
    export.writer.output = Slow()
    monkeypatch.setitem(editor_routes.exports, "late", export)

    async def work(client):
        await client.post("/video_studio/export/end", json={"id": "late"})
        while "late" not in editor_routes.endings:
            await asyncio.sleep(0.01)
        status = (await client.post("/video_studio/export/cancel", json={"id": "late"})).status
        going.set()
        await asyncio.wait([editor_routes.endings["late"][1]])
        return status
    assert api(work) == 200 and set(folder.iterdir()) == before


def test_a_full_disk_leaves_no_unfinished_files(tmp_path, monkeypatch):
    export = encode.Export(str(tmp_path / "film.mp4"), 10, 18, True)
    export.add_sound(0, wav(1))
    export.add_pictures(0, jpeg(50) * 3)
    real = export.writer.output

    class Full:
        def close(self):
            real.close()
            raise av.error.OSError(28, "No space left on device")
    export.writer.output = Full()
    export.close()
    assert list(tmp_path.iterdir()) == []


def test_projects_can_be_read_while_they_are_saved(folders):  # Windows does not replace a file that is open
    key, problems, going = project.create(project.empty() | {"clips": [{"id": str(i), "text": "x" * 200} for i in range(2000)]}), [], threading.Event()

    def read():
        while not going.is_set():
            try:
                assert project.load(key)["clips"] and project.listing()
                project.backup(key)
            except Exception as error:
                problems.append(error)
    readers = [threading.Thread(target=read) for _ in range(3)]
    for reader in readers:
        reader.start()
    try:
        for revision in range(2, 40):
            project.save(key, project.load(key) | {"revision": revision})
    finally:
        going.set()
        for reader in readers:
            reader.join()
    assert problems == [] and project.load(key)["revision"] == 39


def test_a_file_that_is_gone_gives_a_message(folders):
    body = {"src": "/api/video_studio/media/input/video_studio/gone.wav", "lengths": [2, 2], "overlaps": [0, 0], "start": 0, "in": 0, "duration": 4, "fps": 24}
    status, answer = api(lambda client: finished(client, "cut_to_beat", body))
    assert status == 400 and answer["error"]


def test_a_full_disk_gives_a_message(folders, monkeypatch):
    def full(*args):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(project, "write_json", full)

    async def work(client):
        reply = await client.post("/video_studio/projects", json={"name": "a"})
        return reply.status, await reply.json()
    status, answer = api(work)
    assert status == 400 and "No space left" in answer["error"]


def test_a_picture_with_scripts_never_opens_as_a_page(folders):
    (folders / "input/video_studio/a.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>')

    async def work(client):
        return (await client.get("/video_studio/media/input/video_studio/a.svg")).headers
    headers = api(work)
    assert headers["Content-Disposition"] == "attachment" and "sandbox" in headers["Content-Security-Policy"]


@pytest.mark.parametrize("path", ["//evil.example/share/x.png", r"\\evil.example\share\x.png", "/etc/x.png", r"\x.png"])
def test_an_address_of_another_computer_is_never_looked_up(folders, monkeypatch, path):
    touched = []
    monkeypatch.setattr(folder_paths, "get_annotated_filepath", lambda name: touched.append(name))
    with pytest.raises(ValueError):
        project.media_path(project.MEDIA_URL + "input/" + project.quote(path, safe=""))
    assert touched == []


def test_random_places_of_a_clip_give_pictures_of_the_right_time(folders):  # against a slow, obviously correct search
    rng, path = random.Random(4), folders / "input/video_studio/a.mp4"
    times = sorted({round(rng.uniform(0, 3), 3) for _ in range(40)} | {0.0})
    with av.open(str(path), "w") as out:
        video = out.add_stream("h264", rate=1000, options={"bf": "0", "g": "7", "crf": "1"})
        video.width, video.height, video.pix_fmt = 64, 48, "yuv420p"
        for i, at in enumerate(times):
            frame = av.VideoFrame.from_ndarray(np.full(SMALL, 5 + i * 6, np.uint8), format="rgb24")
            frame.pts, frame.time_base = round(at * 1000), Fraction(1, 1000)
            out.mux(video.encode(frame))
        out.mux(video.encode())
    for _ in range(40):
        start, seconds, fps = rng.uniform(0, 2.5), rng.uniform(0.1, 1.5), rng.choice([10, 24, 30])
        found = [round((picture.mean() - 5) / 6) for picture in nodes._frames(str(path), start, seconds, fps)]
        wanted = [max(i for i, at in enumerate(times) if at <= start + (n + 0.5) / fps + 1e-6) for n in range(max(1, round(seconds * fps)))]
        assert len(found) == len(wanted) and sum(a != b for a, b in zip(found, wanted)) == 0, (start, seconds, fps)

