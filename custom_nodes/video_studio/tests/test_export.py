"""Export (AC-C1): encode.Writer, encode.Export, the export routes and project.from_timeline."""
import asyncio
import io
import random
import time
import wave
from pathlib import Path
from types import SimpleNamespace

import av
import folder_paths
import numpy as np
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image
from server import PromptServer

if getattr(PromptServer, "instance", None) is None:
    PromptServer.instance = SimpleNamespace(routes=web.RouteTableDef(), number=0)

from video_studio import editor_routes, encode, project, routes, timeline as tl  # noqa: F401  importing the routes adds them

RATE = 48000
GRAYS = [0, 60, 100, 140, 180, 255]  # one per picture: shows the order as well as the number


def jpeg(color, size=(64, 48), **more):
    out = io.BytesIO()
    Image.new("RGB", size, (color,) * 3 if isinstance(color, int) else color).save(out, "JPEG", quality=95, **more)
    return out.getvalue()


def tone(start, stop):  # left twice as loud as right
    return (np.sin(np.arange(start, stop) * 2 * np.pi * 440 / RATE) * [[0.5], [0.25]]).astype(np.float32)


def wav(seconds):
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setparams((2, 2, RATE, 0, "NONE", ""))
        file.writeframes((tone(0, round(seconds * RATE)).T * 32767).astype("<i2").tobytes())
    return out.getvalue()


def pictures(path):
    with av.open(str(path)) as file:
        return [(frame.time, frame.to_ndarray(format="rgb24")) for frame in file.decode(video=0)]


def grays(path):
    return [round(float(pixels.mean())) for _, pixels in pictures(path)]


def check_sound(path, seconds, heard=None):  # `heard`: silence follows after so many seconds
    with av.open(str(path)) as file:
        to_float = av.AudioResampler("fltp", "stereo", RATE)
        data = np.concatenate([part.to_ndarray() for frame in file.decode(audio=0) for part in to_float.resample(frame)], 1)
    assert data.shape[1] / RATE == pytest.approx(seconds, abs=0.05)  # sound comes in blocks of 0.02 s
    end = round((heard or seconds) * RATE)
    assert end < 9600 or np.sqrt((data[:, 2400:end - 2400] ** 2).mean(1)) == pytest.approx([0.354, 0.177], rel=0.05)
    assert np.abs(data[:, end + 2400:]).max(initial=0) < 0.01


def close_to(values, wanted, tolerance=5):
    return len(values) == len(wanted) and np.abs(np.subtract(values, wanted)).max() <= tolerance


def files(folder):
    return sorted(path for path in folder.rglob("*") if path.is_file())


# ---------- Writer ----------

@pytest.mark.parametrize("width, height", [(64, 48), (65, 49), (33, 48), (2, 2)])
@pytest.mark.parametrize("count", [1, 5])
def test_writer_one_frame_per_picture_in_any_size(tmp_path, width, height, count):
    with encode.Writer(str(tmp_path / "a.mp4"), width, height, 10, sound=tone) as out:
        for _ in range(count):
            out.add_pixels(np.full((height, width, 3), (200, 90, 40), np.uint8))
    frames = pictures(tmp_path / "a.mp4")
    assert [when for when, _ in frames] == pytest.approx([i / 10 for i in range(count)], abs=0.002)
    for _, pixels in frames:
        assert abs(pixels.shape[0] - height) <= 1 and abs(pixels.shape[1] - width) <= 1 and close_to(pixels.mean((0, 1)), (200, 90, 40))
    check_sound(tmp_path / "a.mp4", count / 10)


@pytest.mark.parametrize("width, height", [(96, 48), (97, 49)])
def test_writer_keeps_transparency_in_webm(tmp_path, width, height):
    pixels = np.full((height, width, 4), 255, np.uint8)
    pixels[:, :32, 3], pixels[:, 32:64, 3] = 0, 128
    with encode.Writer(str(tmp_path / "a.webm"), width, height, 10, sound=tone, alpha=True) as out:
        for _ in range(3):
            out.add_pixels(pixels)
    with av.open(str(tmp_path / "a.webm")) as file:
        decoder = av.CodecContext.create("libvpx-vp9", "r")  # the usual decoder drops the transparency
        frames = [frame.to_ndarray(format="rgba")[..., 3] for packet in file.demux(video=0) for frame in decoder.decode(packet)]
    assert len(frames) == 3
    for alpha in frames:
        assert close_to([alpha[:, part].mean() for part in (slice(4, 28), slice(36, 60), slice(68, 92))], [0, 128, 255])
    check_sound(tmp_path / "a.webm", 0.3)


# ---------- Export ----------

def export(folder, *batches, voice=None, fps=10, cuts=()):
    job = encode.Export(str(folder / "film.mp4"), fps, 18, voice is not None)
    try:
        for start, stop in zip([0, *cuts], [*cuts, len(voice or b"")]):
            if voice is not None:
                job.add_sound(start, voice[start:stop])
        for number, data in enumerate(batches):
            job.add_pictures(number, data)
        assert not (folder / "film.mp4").exists()  # only there when complete
        job.finish()
    finally:
        job.close()
    assert files(folder) == [folder / "film.mp4"]
    return folder / "film.mp4"


@pytest.mark.parametrize("seconds, count", [(0.25, 10), (1, 10), (1.5, 10), (1.5, 1)])
def test_sound_is_cut_or_filled_to_the_length_of_the_pictures(tmp_path, seconds, count):
    path = export(tmp_path, jpeg(50) * count, voice=wav(seconds), cuts=(10, 44, 1001))  # cuts go through the header and a sample
    assert len(pictures(path)) == count
    check_sound(path, count / 10, min(seconds, count / 10))


@pytest.mark.parametrize("fps", [1, 23.976, 30, 60])
def test_export_keeps_order_colours_and_speed(tmp_path, fps):
    path = export(tmp_path, b"".join(map(jpeg, GRAYS[:4])), jpeg(GRAYS[4]), jpeg(GRAYS[5]), fps=fps)
    assert close_to(grays(path), GRAYS)
    assert [when for when, _ in pictures(path)] == pytest.approx([i / fps for i in range(6)], abs=0.002)


@pytest.mark.parametrize("size", [(65, 49), (64, 49), (3, 5), (640, 2)])
def test_export_of_one_picture_in_an_odd_size(tmp_path, size):
    (_, pixels), = pictures(export(tmp_path, jpeg((40, 90, 200), size)))
    assert abs(pixels.shape[1] - size[0]) <= 1 and abs(pixels.shape[0] - size[1]) <= 1
    assert close_to(pixels.mean((0, 1)), (40, 90, 200))


CUT = len(jpeg(GRAYS[0])) + 100
ALL = b"".join(map(jpeg, GRAYS))


@pytest.mark.parametrize("batches, wanted", [
    ([ALL[:CUT], ALL[CUT:CUT + 1], ALL[CUT + 1:]], GRAYS),
    ([jpeg(60, comment=jpeg(200, (8, 8))) + jpeg(100)], [60, 100]),  # a preview or colour profile may hold the bytes that begin and end a JPEG
], ids=["cut between batches", "picture inside a picture"])
def test_every_picture_is_one_frame_however_it_arrives(tmp_path, batches, wanted):
    assert close_to(grays(export(tmp_path, *batches)), wanted)


# ---------- the web API ----------

@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.disk_usage", lambda folder: SimpleNamespace(total=2 ** 40, used=0, free=2 ** 40))  # an almost full disk refuses every export
    for kind in ("output", "input", "temp"):
        (tmp_path / kind).mkdir()
        getattr(folder_paths, f"set_{kind}_directory")(str(tmp_path / kind))
    app = web.Application(client_max_size=2 ** 26)
    app.add_routes(PromptServer.instance.routes)
    loop = asyncio.new_event_loop()
    client = TestClient(TestServer(app, loop=loop), loop=loop)

    async def request(path, data=None, method="POST", **query):
        body = {"data": data} if isinstance(data, bytes) else {"json": data}
        async with client.request(method, f"/video_studio/{path}", params=query, **body) as answer:
            return answer.status, await (answer.json() if answer.content_type == "application/json" else answer.text())

    def run(*requests):
        async def together():
            return await asyncio.gather(*requests)
        return loop.run_until_complete(together())

    def wait(answer):  # for the end of a slow job
        stop = time.monotonic() + 20
        while "job" in answer[1] and time.monotonic() < stop:
            answer, _ = run(request(f"job/{answer[1]['job']}", method="GET"), asyncio.sleep(0.02))
        return answer

    def begin(name="film", **more):
        status, answer = run(request("export/begin", {"fps": 10, "name": name, "profile": "small", "hasAudio": False} | more))[0]
        assert status == 200, answer
        return answer["id"]

    def call(*args, **query):
        return run(request(*args, **query))[0]

    loop.run_until_complete(client.start_server())
    yield SimpleNamespace(call=call, request=request, run=run, wait=wait, begin=begin, end=lambda key: wait(call("export/end", {"id": key})),
                          pictures=lambda key, number, data: call("export/pictures", data, id=key, number=number), files=lambda: files(tmp_path), output=tmp_path / "output")
    loop.run_until_complete(client.close())
    loop.close()


def saved(api, answer):
    assert answer[0] == 200, answer
    path = Path(project.media_path(answer[1]["src"]))
    assert api.output in path.parents
    return path


def refused(answer):
    return answer[0] == 400 and isinstance(answer[1], dict) and isinstance(answer[1].get("error"), str) and answer[1]["error"] != ""


def test_the_file_appears_once_when_every_part_is_in(api):
    key, voice, batches = api.begin(hasAudio=True), wav(0.6), [jpeg(a) + jpeg(b) for a, b in zip(GRAYS[::2], GRAYS[1::2])]
    for start, stop in ((0, 10), (10, 50001), (10, 50001), (0, 10), (50001, len(voice))):
        assert api.call("export/sound", voice[start:stop], id=key, offset=start)[0] == 200
    assert api.pictures(key, 0, batches[0])[0] == 200
    again = api.run(*[api.request("export/pictures", batches[1], id=key, number=1) for _ in range(3)])  # sent again while the first one is still at work
    assert [status for status, _ in again] == [200] * 3
    api.pictures(key, 0, batches[0])
    assert api.pictures(key, 2, batches[2])[0] == 200
    early = api.files()
    path = saved(api, api.end(key))
    assert path not in early and api.files() == [path] and close_to(grays(path), GRAYS)
    check_sound(path, 0.6)
    assert api.call("export/cancel", {"id": key})[0] in (200, 400) and api.files() == [path]  # too late to cancel


@pytest.mark.parametrize("numbers", [(1,), (0, 2), (0, 1, 3)])
def test_a_missing_batch_is_refused(api, numbers):
    key = api.begin()
    answers = [api.pictures(key, number, jpeg(60)) for number in numbers]
    assert [status for status, _ in answers[:-1]] == [200] * (len(numbers) - 1) and refused(answers[-1])
    api.call("export/cancel", {"id": key})
    assert api.files() == []


@pytest.mark.parametrize("parts", [
    [], [(0, b"junk" * 50)], [(0, wav(0.3)[:20])], [(5000, wav(0.3)[5000:])], [(0, wav(0.3)[:3000]), (9000, wav(0.3)[9000:])],
], ids=["none", "junk", "half a header", "no beginning", "hole"])
def test_missing_or_broken_sound_is_refused(api, parts):
    key = api.begin(hasAudio=True)
    answers = [api.call("export/sound", data, id=key, offset=offset) for offset, data in parts] + [api.pictures(key, 0, jpeg(60) * 3), api.end(key)]
    assert {status for status, _ in answers} <= {200, 400}, answers
    assert refused(answers[-1]) and api.files() == []


@pytest.mark.parametrize("batches", [
    [], [b"junk" * 50], [jpeg(60), b"junk" * 50], [jpeg(60) + jpeg(90)[:-300]], [jpeg(60)[:-300], jpeg(90)], [jpeg(60) + jpeg(90)[:-300] + jpeg(120)], [jpeg(60)[300:]],
], ids=["none", "junk", "junk later", "last one cut", "first one cut", "middle one cut", "no beginning"])
def test_a_picture_that_cannot_be_read_is_not_dropped_in_silence(api, batches):  # one frame per picture, or no video
    key = api.begin()
    answers = [api.pictures(key, number, data) for number, data in enumerate(batches)] + [api.end(key)]
    assert {status for status, _ in answers} <= {200, 400}, answers
    assert refused(answers[-1]) and api.files() == [], (answers, grays(saved(api, answers[-1])))


def test_another_picture_size_in_the_middle_is_refused_or_fitted(api):
    key = api.begin()
    answers = [api.pictures(key, i, jpeg(60, size)) for i, size in enumerate([(64, 48), (33, 90), (64, 48)])] + [api.end(key)]
    if answers[-1][0] == 200:  # then every picture is there, in one size
        assert [pixels.shape for _, pixels in pictures(saved(api, answers[-1]))] == [(48, 64, 3)] * 3
    else:
        assert refused(answers[-1]) and {status for status, _ in answers} <= {200, 400} and api.files() == []


@pytest.mark.parametrize("sent", [0, 1, 3])
def test_cancel_leaves_nothing(api, sent):
    key = api.begin(hasAudio=True)
    api.call("export/sound", wav(1), id=key, offset=0)
    for number in range(sent):
        assert api.pictures(key, number, jpeg(60) * 4)[0] == 200
    assert api.call("export/cancel", {"id": key})[0] == 200 and api.files() == []
    assert refused(api.pictures(key, sent, jpeg(60))) and refused(api.end(key)) and refused(api.call("export/sound", b"x", id=key, offset=0))
    assert api.files() == []


@pytest.mark.parametrize("pause", [0, 0.01, 0.05])
def test_cancel_while_it_ends_gives_a_whole_file_or_none(api, pause):
    key = api.begin()
    api.pictures(key, 0, jpeg(60) * 40)
    job = api.call("export/end", {"id": key})
    api.run(asyncio.sleep(pause))
    assert api.call("export/cancel", {"id": key})[0] in (200, 400)
    answer = api.wait(job)
    assert refused(answer) and api.files() == [] or len(pictures(saved(api, answer))) == 40 and len(api.files()) == 1


def test_two_exports_with_one_name_at_once(api):
    keys = [api.begin("same"), api.begin("same")]
    for number in range(3):
        api.run(*[api.request("export/pictures", jpeg(gray) * 2, id=key, number=number) for key, gray in zip(keys, (60, 180))])
    first, second = [saved(api, api.wait(job)) for job in api.run(*[api.request("export/end", {"id": key}) for key in keys])]
    assert first != second and api.files() == sorted([first, second])
    assert close_to(grays(first), [60] * 6) and close_to(grays(second), [180] * 6)


NAMES = ["../../evil", "..\\..\\evil", "C:/evil", "/evil", "a/b", "x" * 300, "", " . ", "con", 'a:b?*"<>|', "a\0b", "100% #1 \u2603", "film.mp4", "%date:yyyy%", None, ["a"]]


@pytest.mark.parametrize("change", [{"name": name} for name in NAMES] + [{"profile": "huge"}, {"profile": []}, {"hasAudio": "no"}, {"fps": True}, {"fps": 1e-9}, {"fps": 1000}], ids=repr)
def test_any_name_or_odd_value_is_refused_or_gives_a_file_in_the_output_folder(api, change):
    answer = api.call("export/begin", {"fps": 10, "name": "film", "profile": "best", "hasAudio": False} | change)
    if not refused(answer):
        api.pictures(answer[1]["id"], 0, jpeg(60) * 2)
        answer = api.end(answer[1]["id"])
    if refused(answer):
        assert api.files() == []
    else:
        path = saved(api, answer)
        assert api.files() == [path] and len(pictures(path)) == 2


@pytest.mark.parametrize("name, stem", [("Лето 2026", None), ("夏の旅", None), ("Été à Paris", None), ("हिन्दी फिल्म", None), ("Yay gu\u0308nu\u0308", None), ("My film (1).v2", None), ("...", "export"), ("\u202egpj.evil", "gpj.evil"), ("a\nb\t:c", "abc")])
def test_the_file_is_called_like_the_project(api, name, stem):
    key = api.begin(name)
    api.pictures(key, 0, jpeg(60) * 2)
    path = saved(api, api.end(key))
    assert api.files() == [path] and path.name == f"{stem or name}_00001_.mp4"


@pytest.mark.parametrize("body", [None, [], "text", {}, b"{", b"\xff", *[{"fps": fps} for fps in (0, -1, None, "x", [], float("nan"), float("inf"), 1e300)]], ids=repr)
def test_bad_begin_is_refused(api, body):
    if body and isinstance(body, dict):
        body = {"name": "film", "profile": "best", "hasAudio": False} | body
    assert refused(api.call("export/begin", body)) and api.files() == []


def test_bad_numbers_and_ids_are_refused(api):
    key = api.begin(hasAudio=True)
    for bad in ("-1", "x", "", "1.5", "9" * 30, "nan"):
        assert refused(api.pictures(api.begin(), bad, jpeg(60))) and refused(api.call("export/sound", b"RIFF", id=key, offset=bad)), bad
    for bad in ("", "nope", "../" + key, key + "x"):
        assert refused(api.pictures(bad, 0, jpeg(60))) and refused(api.call("export/sound", b"RIFF", id=bad, offset=0)), bad
    for body in (None, [], {}, {"id": None}, {"id": 5}, {"id": [key]}, {"id": {"a": key}}, {"id": "nope"}):
        assert refused(api.wait(api.call("export/end", body))), body
        assert api.call("export/cancel", body)[0] in (200, 400), body  # nothing to cancel is no harm
    assert api.call("export/sound", wav(0.1), id=key, offset=0)[0] == 200 and api.pictures(key, 0, jpeg(60))[0] == 200  # still alive
    assert len(pictures(saved(api, api.end(key)))) == 1


# ---------- a timeline becomes a project ----------

@pytest.fixture
def film(api):  # two seconds with sound
    with encode.Writer(str(api.output / "my film #1 100%.mp4"), 64, 48, 24, sound=tone) as out:
        for _ in range(48):
            out.add_pixels(np.zeros((48, 64, 3), np.uint8))
    return "my film #1 100%.mp4 [output]"


def convert(film, clips, **more):
    data = tl.normalize({"width": 64, "height": 36, "fps": 24, "clips": [{"src": film} | clip for clip in clips]} | more)
    doc = project.from_timeline(data, "My film")
    media = {item["id"]: item for item in doc["media"]}
    assert len(media) == len(doc["media"]) and len({clip["id"] for clip in doc["clips"]}) == len(doc["clips"])
    for clip in doc["clips"]:
        assert clip["start"] >= 0 and clip["duration"] > 0 and (clip["mediaId"] in media or clip["kind"] == "text")
        if clip["kind"] in ("video", "audio"):
            assert clip["in"] >= 0 and clip["in"] + clip["duration"] * clip["props"].get("speed", 1) <= media[clip["mediaId"]]["duration"] + 0.01
    return data, doc, sorted((clip for clip in doc["clips"] if clip["track"] == "V1"), key=lambda clip: clip["start"])


def test_project_holds_the_whole_timeline(api, film):
    _, doc, shots = convert(film, [{"in": 0.5, "out": 1.5, "volume": 0.5}, {"out": 2, "transition": {"type": "wipe", "duration": 0.5}}],
                            titles=[{"text": "Hi", "start": 0.25, "duration": 1}], audio=[{"src": film, "in": 0.5, "out": 1.5, "start": 0.75, "volume": 0.25}])
    assert (doc["name"], doc["width"], doc["height"], doc["fps"]) == ("My film", 64, 36, 24) and type(doc["revision"]) is int
    assert [shot[key] for shot in shots for key in ("start", "in", "duration")] == pytest.approx([0, 0.5, 1, 0.5, 0, 2])
    assert shots[0]["props"]["volume"] == 0.5 and shots[1]["transitionIn"]["type"] == "wipe"
    title, = (clip for clip in doc["clips"] if clip["kind"] == "text")
    music, = (clip for clip in doc["clips"] if clip["kind"] == "audio")
    assert (title["props"]["text"], title["start"], title["duration"]) == ("Hi", 0.25, 1) and title["track"] in ("V2", "V3")
    assert (music["start"], music["in"], music["duration"], music["props"]["volume"]) == (0.75, 0.5, 1, 0.25) and music["track"][0] == "A"
    assert {Path(project.media_path(item["src"])) for item in doc["media"]} == {api.output / "my film #1 100%.mp4"}
    assert {(item["kind"], item["width"], item["height"], item["audioChannels"]) for item in doc["media"]} == {("video", 64, 48, 2)}


@pytest.mark.parametrize("prompt, studio", [
    ("A robot walks. Static shot, the camera does not move. Beams of light through mist.", {"prompt": "A robot walks.", "direct": {"camera": "still", "light": "misty"}, "quality": "best"}),
    ("Beams of light through mist. A robot walks!", {"prompt": "Beams of light through mist. A robot walks!", "quality": "best"}),  # the user's own words
])
def test_the_form_knows_the_choices_that_a_whole_video_was_made_with(film, prompt, studio):
    _, _, (shot,) = convert(film, [{"out": 1, "prompt": prompt, "quality": "best"}])
    assert shot["props"]["studio"] == studio


@pytest.mark.parametrize("begin", [0, 0.02, 1.5, 1.99])  # on and beside the picture grid of 1/24 s
def test_clips_longer_than_their_file_are_cut(film, begin):
    _, _, shots = convert(film, [{"in": begin, "out": 5}, {"out": 1}], audio=[{"src": film, "out": 60}])
    assert shots[1]["start"] == pytest.approx(shots[0]["duration"]) == pytest.approx(2 - begin, abs=0.05)  # and no gap opens


def test_random_timelines_keep_one_row_and_their_length(film):
    rng = random.Random(3)
    for _ in range(60):
        clips = [{"in": (start := rng.uniform(0, 1)), "out": rng.uniform(start + 0.05, 2), "transition": {"type": rng.choice(tl.TRANSITIONS), "duration": rng.uniform(0, 1)}} for _ in range(rng.randint(1, 6))]
        data, _, shots = convert(film, clips)
        spans, total = tl.layout(data)
        assert len(shots) == len(clips) and shots[0]["start"] == 0 and shots[-1]["start"] + shots[-1]["duration"] == pytest.approx(total / 24, abs=0.05)
        for clip, span, before, after in zip(data["clips"][1:], spans[1:], shots, shots[1:]):
            shared = 0 if clip["transition"]["type"] in ("none", "fade") else span["overlap"] / 24  # through black (fade) nothing overlaps
            assert before["start"] + before["duration"] - after["start"] == pytest.approx(shared, abs=0.01)
            assert shared == 0 or after["transitionIn"]["duration"] == pytest.approx(shared, abs=0.01)


@pytest.mark.parametrize("src", ["gone.mp4 [output]", "../../evil.mp4 [output]", "C:/Windows/win.ini"])
def test_a_missing_file_is_an_error_that_can_be_read(api, src):
    with pytest.raises(ValueError) as error:
        convert(src, [{"out": 1}])
    assert str(error.value)
