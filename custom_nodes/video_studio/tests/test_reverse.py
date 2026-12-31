"""Clips that play backwards: a copy whose pictures and sound run from the end of a part to its start (AC8)."""
import asyncio
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

import av
import numpy as np
import pytest

from test_api import api, refused, spoiled, wrong  # noqa: F401  the fixture and helpers of the other routes
from test_fixes import film, flash_and_beep, folders, recording  # noqa: F401
from video_studio import editor_routes, nodes, project, render

RATE = 48000


def stairs(path, count=24, fps=24, size=(64, 48), tones=None, layout="stereo"):
    """Picture i has the brightness 10 * i. `tones` are (channel, begin, seconds, loudness): each channel can have its own beep."""
    with av.open(str(path), "w") as out:
        video = out.add_stream("h264", rate=fps, options={"crf": "5", "g": "250"})  # one key frame for all
        video.width, video.height, video.pix_fmt = *size, "yuv420p"
        audio = tones and out.add_stream("aac", rate=RATE, layout=layout, bit_rate=384000)
        for i in range(count):
            out.mux(video.encode(av.VideoFrame.from_ndarray(np.full((size[1], size[0], 3), 10 * i % 250, np.uint8), format="rgb24")))
        out.mux(video.encode())
        if tones:
            samples = np.zeros((av.AudioLayout(layout).nb_channels, round(count / fps * RATE)), np.float32)
            for channel, begin, seconds, loud in tones:
                at = np.arange(round(begin * RATE), round((begin + seconds) * RATE))
                samples[channel, at] = loud * np.sin(at * 0.06)
            for first in range(0, samples.shape[1], 1024):
                frame = av.AudioFrame.from_ndarray(np.ascontiguousarray(samples[:, first:first + 1024]), format="fltp", layout=layout)
                frame.sample_rate, frame.pts, frame.time_base = RATE, first, Fraction(1, RATE)
                out.mux(audio.encode(frame))
            out.mux(audio.encode())
    return str(path)


def light(path):
    with av.open(str(path)) as file:
        return [round(float(frame.to_ndarray(format="rgb24").mean()) / 10) for frame in file.decode(video=0)]


def samples(path, layout):
    with av.open(str(path)) as file:
        assert file.streams.audio[0].layout.name == layout
        found = [frame.to_ndarray() for frame in file.decode(audio=0)]
    return np.concatenate(found, 1)


def turn(folders, source, start=0, seconds=1, sound=None):  # noqa: F811
    target = str(folders / "back.mp4")
    nodes.backwards(source, sound or source, start, seconds, target)
    return target


@pytest.mark.parametrize("pictures", [1, 5, 1000])
def test_every_picture_is_there_once_in_the_opposite_order(folders, monkeypatch, pictures):  # noqa: F811
    """Also where two pieces meet that were read one after the other."""
    monkeypatch.setattr(nodes, "PIECE", pictures * 64 * 48 * 3)
    source = stairs(folders / "a.mp4")
    assert light(turn(folders, source)) == list(range(23, -1, -1))
    assert light(turn(folders, source, 0.25, 0.5)) == list(range(17, 5, -1))  # pictures 6 to 17
    assert light(turn(folders, source, 0.5, 60)) == list(range(23, 11, -1))  # the file ends before


def test_only_a_few_pictures_are_in_the_memory(folders, monkeypatch):  # noqa: F811
    monkeypatch.setattr(nodes, "PIECE", 4 * 64 * 48 * 3)
    real, asked = nodes._frames, []
    monkeypatch.setattr(nodes, "_frames", lambda path, start, seconds, fps: asked.append(round(seconds * fps)) or real(path, start, seconds, fps))
    turn(folders, stairs(folders / "a.mp4"))
    assert max(asked) == 4 and sum(asked) == 24


def test_picture_and_sound_stay_together(folders):  # noqa: F811
    for late, start, count in ((0.0, 0, 60), (1.0, 0.5, 45)):
        film(folders / "a.mp4", [i / 30 for i in range(60)], 1.2, beep=1.2, sound_from=late, seconds=2)
        end = render.media_info(str(folders / "a.mp4"))["duration"]  # a little less than 2 s: the last picture of this film is very short
        white, beep, made, _ = flash_and_beep(turn(folders, str(folders / "a.mp4"), start, end - start))  # both last from 1.2 to 1.3 s
        assert white == pytest.approx(end - 1.3, abs=1 / 30) and beep == pytest.approx(end - 1.3, abs=1 / 30) and made == count


def test_uneven_pictures_keep_their_time(folders):  # noqa: F811
    film(folders / "a.mp4", [i / 30 for i in range(30)] + [1 + i / 10 for i in range(11)], 0.5)
    white, _, count, last = flash_and_beep(turn(folders, str(folders / "a.mp4"), 0, 2))
    assert white == pytest.approx(1.4, abs=0.05) and count == pytest.approx(60, abs=1) and last + 1 / 30 == pytest.approx(2, abs=0.05)


def test_one_channel_without_a_name_stays_one_channel(folders):  # noqa: F811
    """PCM in MKV and AVI says only how many channels there are."""
    source = stairs(folders / "a.mp4", 48, tones=[(0, 0.2, 0.2, 0.5)], layout="mono")
    with av.open(source) as whole, av.open(str(folders / "a.mkv"), "w") as out:
        picture, sound = out.add_stream_from_template(whole.streams.video[0]), out.add_stream("pcm_s16le", rate=RATE, layout="mono")
        for packet in whole.demux(video=0):
            if packet.dts is not None:
                packet.stream = picture
                out.mux(packet)
        for frame in whole.decode(audio=0) if not whole.seek(0) else ():
            out.mux(sound.encode(frame))
        out.mux(sound.encode(None))
    with av.open(str(folders / "a.mkv")) as file:
        assert file.streams.audio[0].codec_context.layout.name not in nodes.AAC_LAYOUTS  # or this test shows nothing
    assert nodes._layout(str(folders / "a.mkv")) == "mono"


@pytest.mark.parametrize("layout, name", [(name, name) for name in ("mono", "stereo", "2.1", "3.0", "4.0", "quad", "5.0", "5.1", "6.1(back)", "7.1")])
def test_every_channel_keeps_its_place_and_loudness(folders, layout, name):  # noqa: F811
    """The editor makes one clip for each channel, and each of them plays its channel of the copy."""
    channels = [channel for channel, kind in enumerate(av.AudioLayout(layout).channels) if kind.name != "LFE"]  # that one is for deep sounds only
    source = stairs(folders / "a.mp4", 48, tones=[(channel, 0.2 + 0.25 * i, 0.2, 0.5) for i, channel in enumerate(channels)], layout=layout)
    found = samples(turn(folders, source, 0, 2), name)
    for i, channel in enumerate(channels):
        loud = np.flatnonzero(np.abs(found[channel]) > 0.25) / RATE
        assert loud[0] == pytest.approx(2 - 0.4 - 0.25 * i, abs=0.06) and loud[-1] == pytest.approx(2 - 0.2 - 0.25 * i, abs=0.06), f"channel {channel}"
        assert np.abs(found[channel]).max() == pytest.approx(0.5, abs=0.07)


def test_the_sound_can_come_from_another_file_or_be_missing(folders):  # noqa: F811
    source, other = stairs(folders / "a.mp4"), stairs(folders / "b.mp4", tones=[(0, 0.1, 0.2, 0.5), (1, 0.1, 0.2, 0.5)])
    with av.open(turn(folders, source)) as silent:
        assert not silent.streams.audio
    beep = flash_and_beep(turn(folders, source, sound=other))[1]
    assert beep == pytest.approx(0.7, abs=0.05)


def test_what_cannot_run_backwards_says_why_and_leaves_no_file(folders):  # noqa: F811
    recording(folders / "glass.webm", [i / 25 for i in range(10)], see_through=True)
    film(folders / "a.mp4", [0, 0.1, 0.2], 0.1)
    (folders / "broken.mp4").write_bytes(b"no film")
    from PIL import Image
    Image.new("RGB", (64, 48)).save(folders / "a.png")
    for name, start, why in (("glass.webm", 0, "see-through"), ("a.mp4", 50, "behind the end"), ("a.png", 0, "Only a video"), ("broken.mp4", 0, "")):
        with pytest.raises((ValueError, av.FFmpegError), match=why):
            turn(folders, str(folders / name), start)
        assert not list(folders.glob("back.mp4*")), name


def test_a_recording_made_in_a_browser_can_run_backwards(folders):  # noqa: F811
    recording(folders / "a.webm", [i / 25 for i in range(50)])
    assert flash_and_beep(turn(folders, str(folders / "a.webm"), 0, 2))[2] == pytest.approx(50, abs=2)


# ---------- found by the independent testers ----------

@pytest.mark.parametrize("longer", [0.02, 0.06, 0.08, 0.099])
def test_sound_that_is_a_little_longer_than_the_picture(folders, longer):  # noqa: F811
    """The browser counts it, so the whole clip is 2.08 s long, and shows its last picture until then (AC8)."""
    source = folders / "a.mp4"
    with av.open(str(source), "w") as out:
        video, audio = out.add_stream("h264", rate=25, options={"crf": "5"}), out.add_stream("aac", rate=RATE, layout="mono")
        video.width, video.height, video.pix_fmt = 64, 48, "yuv420p"
        for i in range(50):
            out.mux(video.encode(av.VideoFrame.from_ndarray(np.full((48, 64, 3), 4 * i + 4, np.uint8), format="rgb24")))
        out.mux(video.encode())
        at = np.arange(round((2 + longer) * RATE))
        for first in range(0, len(at), 1024):
            part = at[first:first + 1024]
            frame = av.AudioFrame.from_ndarray(np.where((part >= RATE) & (part < 1.2 * RATE), 0.5 * np.sin(part * 0.06), 0).astype(np.float32)[None], format="fltp", layout="mono")
            frame.sample_rate, frame.pts, frame.time_base = RATE, first, Fraction(1, RATE)
            out.mux(audio.encode(frame))
        out.mux(audio.encode())
    target = turn(folders, str(source), 0, 2 + longer)
    assert 2 + longer - 0.001 <= render.media_info(target)["duration"] < 2 + longer + 0.041
    loud = np.flatnonzero(np.abs(samples(target, "mono")[0]) > 0.25) / RATE
    end = render.media_info(target)["duration"]
    assert loud[0] == pytest.approx(end - 1.2, abs=0.03) and loud[-1] == pytest.approx(end - 1, abs=0.03)
    seen = light(target)
    assert seen[0] == seen[1] == light(source)[-1] and seen[-1] == 0


@pytest.mark.parametrize("name", ["a.mp4", "a.mov", "a.mkv"])
def test_pictures_before_an_open_key_frame_are_not_lost(folders, monkeypatch, name):  # noqa: F811
    """Some pictures follow a key frame in the file but are shown before it."""
    with av.open(str(folders / name), "w") as out:
        video = out.add_stream("h264", rate=24, options={"crf": "5", "x264-params": "open-gop=1:bframes=3:b-adapt=0:keyint=12:min-keyint=12:scenecut=0"})
        video.width, video.height, video.pix_fmt = 64, 48, "yuv420p"
        for i in range(48):
            out.mux(video.encode(av.VideoFrame.from_ndarray(np.full((48, 64, 3), 5 * i, np.uint8), format="rgb24")))
        out.mux(video.encode())
    source = str(folders / name)
    for first in range(45):
        found = [round(float(pixels.mean()) / 5) for pixels in nodes._frames(source, first / 24, 3 / 24, 24)]
        assert found == [first, first + 1, first + 2]
        reader = render.FrameSource(source, {"in": first / 24, "fit": "contain", "color": {"brightness": 1, "contrast": 1, "saturation": 1, "temperature": 0}}, 64, 48, "cpu")
        assert round(float(reader.frame_at(first / 24).mean()) * 51) == first
        reader.close()
    monkeypatch.setattr(nodes, "PIECE", 10 * 64 * 48 * 3)
    with av.open(turn(folders, source, 0, 2)) as file:
        assert [round(float(frame.to_ndarray(format="rgb24").mean()) / 5) for frame in file.decode(video=0)] == list(range(47, -1, -1))


@pytest.mark.parametrize("name, options", [("a.ts", {}), ("a.ts", {"g": "24"}), ("a.mpg", {}), ("a.avi", {"bf": "0"}), ("a.mkv", {})])
def test_the_first_pictures_of_other_kinds_of_files_are_not_lost(folders, name, options):  # noqa: F811
    """A reader of MPEG files that is asked for the start lands behind the first key frame, and some other readers refuse a time before the start."""
    with av.open(str(folders / name), "w") as out:
        video = out.add_stream("mpeg2video" if name == "a.mpg" else "h264", rate=25, options=options)
        video.width, video.height, video.pix_fmt, video.bit_rate = 64, 48, "yuv420p", 2_000_000
        for i in range(48):
            out.mux(video.encode(av.VideoFrame.from_ndarray(np.full((48, 64, 3), 5 * i, np.uint8), format="rgb24")))
        out.mux(video.encode())
    shown = [round(float(picture.mean()) / 5) for picture in nodes._frames(str(folders / name), 0, 0.4, 25)]
    assert shown == pytest.approx(list(range(10)), abs=1)
    assert shown[0] == 0 and shown[-1] in (8, 9, 10)


def test_a_very_short_part_at_the_end_of_the_file(folders):  # noqa: F811
    assert light(turn(folders, stairs(folders / "a.mp4"), 0.97, 0.05))[-1] == 23


def test_copies_that_wait_leave_the_threads_to_the_rest(api, tmp_path, monkeypatch):  # noqa: F811
    stairs(tmp_path / "input/a.mp4")
    real = nodes.Writer.add_pixels
    monkeypatch.setattr(nodes.Writer, "add_pixels", lambda self, pixels: (time.sleep(0.1), real(self, pixels)))

    async def work():
        asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(2))  # a small computer
        tasks = [asyncio.create_task(editor_routes.reverse(ask(seconds=0.5 + i / 24)[2])) for i in range(6)]
        await asyncio.sleep(0.3)
        assert await asyncio.wait_for(asyncio.to_thread(lambda: "saved"), 1) == "saved"
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    asyncio.run(work())
    editor_routes._copies.submit(int).result(5)


# ---------- the route ----------

def ask(**more):
    return ("POST", "reverse", {"src": project.media_url("a.mp4 [input]"), "in": 0, "seconds": 1} | more)


@pytest.mark.parametrize("path, body", [("reverse", {"in": 0, "seconds": 1}), ("denoise", {"amount": "light"})])
def test_a_finished_copy_does_not_wait_for_other_work(api, tmp_path, path, body):  # noqa: F811
    stairs(tmp_path / "input/a.mp4", tones=[(0, 0.2, 0.2, 0.5)])
    request, go_on = ("POST", path, {"src": project.media_url("a.mp4 [input]")} | body), threading.Event()
    first = api(*request).data
    editor_routes._copies.submit(go_on.wait, 60)
    try:
        began = time.monotonic()
        assert api(*request).data == first and "src" in first and time.monotonic() - began < 20
    finally:
        go_on.set()


def test_a_copy_is_made_once_for_each_state_of_the_file(api, tmp_path):  # noqa: F811
    stairs(tmp_path / "input/a.mp4", tones=[(0, 0.1, 0.2, 0.5)])
    kept = (tmp_path / "input/a.mp4").read_bytes()
    many = api.all([ask()] * 6, limit=6)
    assert len({reply.data["src"] for reply in many}) == 1 and many[0].data["kind"] == "video" and many[0].data["duration"] == pytest.approx(1, abs=0.001) and "backwards" in many[0].data["name"]
    folder = tmp_path / "output/video_studio/reversed"
    first = os.listdir(folder)
    assert len(first) == 1 and light(folder / first[0]) == list(range(23, -1, -1)) and (tmp_path / "input/a.mp4").read_bytes() == kept
    assert api(*ask(seconds=0.5)).data["src"] != many[0].data["src"] and len(os.listdir(folder)) == 2
    stairs(tmp_path / "input/a.mp4", 30)
    assert api(*ask()).data["src"] != many[0].data["src"] and len(os.listdir(folder)) == 3


@pytest.mark.parametrize("wrong", [{"src": None}, {"src": "../a.mp4"}, {"src": "/view?filename=gone.mp4&type=input"}, {"src": 5}, {"in": -1}, {"in": "x"}, {"in": None}, {"seconds": 0}, {"seconds": None}, {"seconds": []}, {"sound": 7}, {"sound": "/etc/passwd"}])
def test_a_wrong_request_is_refused(api, tmp_path, wrong):  # noqa: F811
    stairs(tmp_path / "input/a.mp4")
    assert refused(api(*ask(**wrong)))
    assert not (tmp_path / "output/video_studio/reversed").exists() or not os.listdir(tmp_path / "output/video_studio/reversed")


def test_junk_in_any_field_is_never_a_crash(api, tmp_path):  # noqa: F811
    stairs(tmp_path / "input/a.mp4")
    body = ask(sound=project.media_url("a.mp4 [input]"))[2]
    requests = [("POST", "reverse", junk) for junk in spoiled(body)]
    assert api("POST", "reverse", body).status == 200 and wrong(requests, api.all(requests, limit=4)) == []


def test_stop_ends_the_work_and_leaves_no_file(api, tmp_path, monkeypatch):  # noqa: F811
    """The next one does not wait behind work that nobody wants any more."""
    stairs(tmp_path / "input/a.mp4")
    real, begun = nodes.Writer.add_pixels, threading.Event()

    def slow(self, pixels):
        begun.set()
        time.sleep(0.2)  # 24 pictures: 5 seconds
        real(self, pixels)
    monkeypatch.setattr(nodes.Writer, "add_pixels", slow)

    async def work():
        task = asyncio.create_task(editor_routes.reverse(ask()[2]))
        await asyncio.to_thread(begun.wait, 10)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        started = time.monotonic()
        await asyncio.wrap_future(editor_routes._copies.submit(int))
        assert time.monotonic() - started < 2
    asyncio.run(work())
    assert os.listdir(tmp_path / "output/video_studio/reversed") == []
