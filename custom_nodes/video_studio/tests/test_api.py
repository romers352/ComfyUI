import asyncio
import io
import json
import os
import pathlib
import re
import uuid
import wave
from collections import namedtuple
from types import SimpleNamespace
from urllib.parse import quote

import numpy as np
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image
from yarl import URL

import folder_paths
from server import PromptServer

Reply = namedtuple("Reply", "status data headers")
API, KEY = "/api/video_studio/", str(uuid.UUID(int=5))
SRC = API + "media/output/a.wav"
BEAT = {"src": SRC, "in": 0, "start": 0, "duration": 6, "fps": 24, "lengths": [1.4, 1.4], "overlaps": [0, 0]}
WORDS = [{"w": "héllo 日本 🎬", "t0": 0, "t1": 0.5}, {"w": "you", "t0": 0.5, "t1": 1}]
JUNK = [None, True, -1, 0, 1.5, 1e308, 10 ** 400, float("nan"), float("inf"), "", "x", "\ud800", "a\0b", [], [None], [[]], {}, {"a": []}]
BAD_BODIES = [b"", b"{", b"[]", b"null", b"5", b'"x"', b"\xff\xfe", b'{"revision": 9, "a": ' + b"[" * 200000, b'{"revision": ' + b"9" * 5000 + b"}"]


def wav(seconds=0.1, rate=8000):
    """A click track: 0.25, 0.75, 1.25 ... seconds."""
    file, at = io.BytesIO(), np.arange(int(seconds * rate)) - rate // 4
    with wave.open(file, "wb") as out:
        out.setparams((1, 2, rate, 0, "NONE", ""))
        out.writeframes(np.where(at % (rate // 2) < 80, 20000, 0).astype(np.int16).tobytes())
    return file.getvalue()


@pytest.fixture
def api(tmp_path, monkeypatch):
    """api(method, path, body) asks a real server whose media folders are in tmp_path; api.all([...]) sends many requests, in order or `limit` at once."""
    monkeypatch.setattr(PromptServer, "instance", SimpleNamespace(routes=web.RouteTableDef(), number=0), raising=False)
    from video_studio import editor_routes, models, routes  # noqa: F401  the routes are added when they are imported
    monkeypatch.setattr(models, "installed", lambda *args, **more: True)  # as if every AI model were there
    for folder in ("output", "input", "temp"):
        (tmp_path / folder).mkdir()
        monkeypatch.setattr(folder_paths, f"{folder}_directory", str(tmp_path / folder))
    (tmp_path / "output/a.wav").write_bytes(wav(6))

    async def ask(client, method, path, body=None):
        url = str(client.make_url("/"))[:-1] + (path if path.startswith("/") else API + path)
        async with client.session.request(method, URL(url, encoded=True), data=json.dumps(body).encode() if isinstance(body, dict) else body) as reply:  # encoded: ".." is sent as it is
            data = await reply.read()
        if reply.content_type == "application/json":
            try:
                data = json.loads(data, parse_constant=int)  # NaN and Infinity are an error, as in a browser
            except ValueError:
                return Reply("no browser can read the answer", data, reply.headers)
        if isinstance(data, dict) and "job" in data:
            await asyncio.sleep(0.01)
            return await ask(client, "GET", f"job/{data['job']}")
        return Reply(reply.status, data, reply.headers)

    async def serve(requests, limit):
        app, free = web.Application(client_max_size=100 << 20), asyncio.Semaphore(limit)  # ComfyUI's own size limit, so that only the add-on's limit is tested
        app.add_routes(routes.routes)
        app.add_routes([web.route(r.method, "/api" + r.path, r.handler, **r.kwargs) for r in routes.routes if isinstance(r, web.RouteDef)])  # as ComfyUI does
        async with TestClient(TestServer(app)) as client:
            async def turn(request):
                async with free:
                    return await ask(client, *request)
            return await asyncio.wait_for(asyncio.gather(*map(turn, requests)), 30)

    def api(*request):
        return api.all([request])[0]
    api.all = lambda requests, limit=1: asyncio.run(serve(requests, limit))
    return api


def refused(reply, *also):
    return reply.status == 400 and isinstance(reply.data, dict) and bool(reply.data["error"]) or reply.status in also


def wrong(requests, replies):
    """The requests that were neither done nor refused with status 400 and a text."""
    return [f"{reply.status}: {re.sub('0{9,}', '0..0', str(request))}" for request, reply in zip(requests, replies, strict=True) if reply.status != 200 and not refused(reply)]


def spoiled(body):
    """Copies of a JSON value in which one value, at any depth, is junk."""
    for key in body if isinstance(body, dict) else range(len(body)):
        for value in JUNK + (list(spoiled(body[key])) if isinstance(body[key], (dict, list)) else []):
            yield body | {key: value} if isinstance(body, dict) else body[:key] + [value] + body[key + 1:]


def test_a_result_waits_for_a_page_that_asks_late(api):
    from video_studio import routes
    routes.jobs.clear()
    assert refused(api("POST", "reverse", {}))
    [first] = routes.jobs
    api.all([("POST", "reverse", {})] * 100)
    assert refused(api("GET", f"job/{first}"))  # its own answer, not "This job is gone"


def files(folder):
    """Every file but the sound that each test begins with."""
    return {name: path.read_bytes() for path in folder.rglob("*") if path.is_file() and (name := path.relative_to(folder).as_posix()) != "output/a.wav"}


def new_project(api, name="Good"):
    key = api("POST", "projects", {"name": name}).data["id"]
    return key, api("GET", f"projects/{key}").data


def part(name, start=0, stop=None, key=None, data=wav()):
    return "POST", f"upload?id={key or uuid.uuid4()}&name={quote(name, safe='')}&offset={start}" + "&last=1" * (stop is None), data[start:stop]


def test_media_files_are_served_and_scripts_in_an_svg_cannot_run(api, tmp_path):
    for name in ("sub folder/Отпуск é 日本 🎬.wav", "100% #1 &+;=.wav", "a.b..wav", "a.svg", "b.SVG"):
        for folder in ("output", "input", "temp"):
            (tmp_path / folder / name).parent.mkdir(exist_ok=True)
            (tmp_path / folder / name).write_bytes(folder.encode())
            reply = api("GET", f"media/{folder}/{quote(name)}")
            assert reply[:2] == (200, folder.encode())
        if name.lower().endswith("svg"):
            rules = {rule.split()[0]: rule.split()[1:] for rule in reply.headers["Content-Security-Policy"].split(";") if rule.strip()}
            assert rules.get("script-src", rules.get("default-src")) == ["'none'"] or "allow-scripts" not in rules.get("sandbox", ["allow-scripts"])


OUTSIDE = [
    "output/../secret.wav", "output/../../secret.wav", "output/%2e%2e/secret.wav", "output/..%2Fsecret.wav", "output/..%5Csecret.wav", "output/..\\secret.wav", "output/%252e%252e%252fsecret.wav", "output/sub/../../secret.wav",
    "output/..%2Foutput2/secret.wav", "output/%c0%ae%c0%ae/secret.wav", "../secret.wav", "..%2Fsecret.wav", "output2/secret.wav", "%2e/secret.wav", "output/{path}", "output//{path}", "output/{encoded}", "output/%5C%5C%3F%5C{encoded}", "{encoded}",
    "output/C:secret.wav", "output/secret.json", "output/secret.html", "output/secret.HTML", "output/secret.js", "output/secret.txt", "output/secret.py", "output/secret", "output/secret.json.", "output/secret.json%20", "output/secret.json::$DATA",
    "output/secret.json%00.wav", "output/%00.wav", "output/a.wav%00", "output/folder.wav", "output/", "output", "output/CON.wav", "output/nul", "output/NUL.wav", "output/COM1.mp4", "output/" + "a" * 5000 + ".wav",
]


def test_nothing_else_is_served(api, tmp_path):
    (tmp_path / "output2").mkdir()  # a neighbour whose name begins like the allowed folder
    (tmp_path / "output/folder.wav").mkdir()
    for name in ["secret.wav", "output2/secret.wav"] + ["output/secret" + end for end in (".json", ".html", ".js", ".txt", ".py", "")]:
        (tmp_path / name).write_bytes(b"SECRET")
    secret = (tmp_path / "secret.wav").as_posix()
    replies = api.all([("GET", "media/" + path.format(path=secret, encoded=quote(secret.replace("/", "\\"), safe=""))) for path in OUTSIDE])
    assert [(path[:40], reply.status) for path, reply in zip(OUTSIDE, replies, strict=True) if reply.status not in (400, 403, 404) or "SECRET" in str(reply.data)] == []


def test_media_list_is_newest_first_and_every_address_opens(api, tmp_path):
    (tmp_path / "output/video_studio").mkdir()
    for age, name in enumerate(["b é #1%.mp4", "a.mp4", "c.mp4", "notes.json"]):
        (tmp_path / "output/video_studio" / name).write_bytes(name.encode())
        os.utime(tmp_path / "output/video_studio" / name, (1e9 - age, 1e9 - age))
    found = api("GET", "media").data
    assert [api("GET", item["src"]).data.decode() for item in found] == [item["name"] for item in found] == ["b é #1%.mp4", "a.mp4", "c.mp4"]


def picture(path, size=(64, 36), color="red"):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


def test_the_pool_lists_all_that_was_made_and_all_assets_newest_first(api, tmp_path):
    shown = ["output/a.wav", "output/ComfyUI_00001_.png", "output/video/100% é #1 日本.mp4", "output/video_studio/shot_01_00001_.mp4", "input/logo.svg", "input/my films/Tag 1.MOV", "input/video_studio/still.png"]
    hidden = ["output/notes.json", "output/.trash/old.mp4", "output/.hidden.png", "input/clipspace/mask.png", "temp/preview.png",
              *(f"output/video_studio/{name}/x.mp4" for name in ("denoised", "reversed", "transcripts", "projects", "presets", "templates"))]
    for age, name in enumerate(shown + hidden):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(name.encode())
        os.utime(tmp_path / name, (1e9 - age, 1e9 - age))
    found = api("GET", "files").data
    assert found["more"] == {"output": 0, "input": 0} and [f"{item['folder']}/{item['name']}" for item in found["files"]] == shown
    assert [reply.data.decode() for reply in api.all([("GET", item["src"]) for item in found["files"]])] == shown
    assert [item["kind"] for item in found["files"]] == ["audio", "image", "video", "video", "svg", "video", "image"]
    assert found["files"][0]["changed"] == 1e12 and found["files"][0]["size"] == len("output/a.wav")


def test_a_pool_without_files_or_folders_is_empty(api, tmp_path):
    (tmp_path / "output/a.wav").unlink()
    nothing = {"files": [], "more": {"output": 0, "input": 0}}
    assert api("GET", "files").data == nothing
    for folder in ("output", "input"):
        (tmp_path / folder).rmdir()
    assert api("GET", "files").data == nothing


def test_a_pool_with_very_many_files_shows_the_newest_and_says_how_many_are_left_out(api, tmp_path):
    from video_studio import project
    for i in range(8):
        os.utime(picture(tmp_path / f"output/{i}.png"), (1e9 + i, 1e9 + i))
    os.utime(tmp_path / "output/a.wav", (1, 1))
    os.utime(picture(tmp_path / "input/mine.png"), (2, 2))  # older than all of them, but in the other folder
    found, more = project.files(limit=3)
    assert [item["name"] for item in found] == ["7.png", "6.png", "5.png", "mine.png"] and more == {"output": 6, "input": 0}


def link(place, target):
    try:
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(target), str(place))
        else:
            place.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("links are not possible here")


def test_links_neither_hang_the_pool_nor_lead_it_out_of_the_folders(api, tmp_path):
    (tmp_path / "output/sub").mkdir()
    picture(tmp_path / "outside/deep/secret.png")
    picture(tmp_path / "input/mine.png")
    link(tmp_path / "output/sub/back", tmp_path / "output")
    link(tmp_path / "output/outside", tmp_path / "outside")
    link(tmp_path / "output/my inputs", tmp_path / "input")
    assert [f"{item['folder']}/{item['name']}" for item in api("GET", "files").data["files"]] == ["output/a.wav", "input/mine.png"]


def test_one_odd_name_or_dead_link_does_not_hide_the_other_files(api, tmp_path, monkeypatch):
    from video_studio import project
    names = ["a.wav", "0 half an emoji \ud83d.png", "gone.png", "z.png"]
    real = os.scandir

    class Entry:  # as a folder on Linux gives it: a name that is no text, and a link to a file that was deleted
        def __init__(self, name):
            self.name, self.path = name, str(tmp_path / "output" / name)

        def is_dir(self):
            return False

        def is_symlink(self):
            return self.name == "gone.png"

        def stat(self):
            if self.name == "gone.png":
                raise FileNotFoundError
            return os.stat(tmp_path / "output/a.wav")
    monkeypatch.setattr(project.os, "scandir", lambda folder: [Entry(name) for name in names] if str(folder).endswith("output") else real(folder))
    reply = api("GET", "files")
    assert reply.status == 200 and [item["name"] for item in reply.data["files"]] == ["a.wav", "z.png"]


def test_two_pages_can_ask_for_the_same_small_picture_at_once(api, tmp_path):
    for i in range(12):
        picture(tmp_path / f"output/{i}.png", (900, 500))
    replies = api.all([("GET", f"small/output/{i}.png{more}") for i in range(12) for more in ("", "?v=1", "", "?v=2")], limit=8)
    assert {reply.status for reply in replies} == {200} and list((tmp_path / "temp").rglob("*.part")) == []


def test_small_pictures_for_pictures_and_videos(api, tmp_path):
    import av
    picture(tmp_path / "output/wide é #1.png", (1600, 400))
    with av.open(str(tmp_path / "output/film.mp4"), "w") as film:
        stream = film.add_stream("libx264", rate=10)
        stream.width, stream.height, stream.pix_fmt = 640, 1280, "yuv420p"
        for _ in range(3):
            film.mux(stream.encode(av.VideoFrame.from_ndarray(np.full((1280, 640, 3), 200, np.uint8))))
        film.mux(stream.encode())
    for name, shape in (("wide é #1.png", 4), ("film.mp4", 0.5)):
        for more, cache in (("?v=5", "immutable"), ("", "no-cache")):
            reply = api("GET", f"small/output/{quote(name)}{more}")
            assert reply.status == 200 and cache in reply.headers["Cache-Control"]
        with Image.open(io.BytesIO(reply.data)) as small:
            assert small.format == "JPEG" and max(small.size) <= 360 and small.width / small.height == pytest.approx(shape, rel=0.02)
    before = reply.data
    picture(tmp_path / "output/film.mp4".replace("film.mp4", "wide é #1.png"), (400, 400))  # the same name, another picture
    with Image.open(io.BytesIO(api("GET", f"small/output/{quote('wide é #1.png')}").data)) as small:
        assert small.width == small.height and before


def test_there_is_no_small_picture_of_anything_else(api, tmp_path):
    (tmp_path / "output/broken.mp4").write_bytes(b"not a film")
    (tmp_path / "output/broken.png").write_bytes(b"not a picture")
    (tmp_path / "output/notes.txt").write_bytes(b"SECRET")
    picture(tmp_path / "secret.png")
    names = ["output/a.wav", "output/broken.mp4", "output/broken.png", "output/notes.txt", "output/gone.png", "output/../secret.png", "output/..%2Fsecret.png", "output/..%5Csecret.png", f"output/{quote(str(tmp_path / 'secret.png'), safe='')}", "other/x.png", "output/%00.png"]
    assert {name: reply.status for name, reply in zip(names, api.all([("GET", f"small/{name}") for name in names])) if reply.status not in (400, 403, 404)} == {}


SHOT = {"kind": "shot", "text": "A robot walks", "width": 1280, "height": 720, "seconds": 2, "quality": "standard"}


def test_a_shot_takes_the_choices_of_the_director_and_a_start_picture(api, tmp_path):
    picture(tmp_path / "input/my é.png")
    config = api("GET", "config").data
    assert set(config["director"]) == {"camera", "lens", "light", "film"} and all(kind["label"] and len(kind["names"]) > 4 for kind in config["director"].values())
    assert [key for key, quality in config["qualities"].items() if quality["picture"]] == ["fast", "standard", "sound"]

    def prompts(**more):
        return [node["inputs"]["text"] for node in api("POST", "task", SHOT | more).data["workflow"].values() if node["class_type"] == "CLIPTextEncode"]
    plain = prompts()
    assert prompts(direct={}) == prompts(direct=None) == prompts(direct={"camera": ""}) == plain and "A robot walks" in plain
    said = next(text for text in prompts(direct={"camera": "push in", "film": "35mm film"}) if text.startswith("A robot walks"))
    assert "pushes in" in said and "35mm film" in said and "lens" not in said
    names = [node["inputs"]["image"] for node in api("POST", "task", SHOT | {"picture": API + "media/input/" + quote("my é.png")}).data["workflow"].values() if node["class_type"] == "LoadImage"]
    assert names == ["my é.png [input]"]
    # the shot is made again: the words of the last time are in its prompt already
    assert next(text for text in prompts(text=said, direct={"camera": "push in", "film": "35mm film"}) if text.startswith("A robot walks")) == said
    still = next(text for text in prompts(text=said, direct={"camera": "still"}) if text.startswith("A robot walks"))
    assert "does not move" in still and "pushes in" not in still and "35mm film" in still


@pytest.mark.parametrize("there, first", [((), "fast"), (("strong",), "strong"), (("small",), "small"), (("standard", "strong"), "strong"), (("best", "fast"), "fast")])
def test_the_page_starts_with_a_model_that_is_there(api, monkeypatch, there, first):
    """In Colab only one is downloaded, and every new address forgets the last choice."""
    from video_studio import models, recipes
    files = {path for quality in there for _, _, path in models.QUALITY_FILES[quality]}
    monkeypatch.setattr(models, "installed", lambda folder, path, repo=None: path in files)
    found = list(api("GET", "config").data["qualities"])
    assert found[0] == first and sorted(found) == sorted(recipes.QUALITIES)


@pytest.mark.parametrize("prompt, direct, wanted", [  # the user's own words stay as they are, also where they sound like ours
    ("An old man works in a cellar. Warm flickering candlelight in the dark. Outside it snows.", {"light": "misty"}, "An old man works in a cellar. Warm flickering candlelight in the dark. Outside it snows. Beams of light through mist."),
    ("Close view of a watch, filmed with a 35mm lens, natural perspective. The hands turn.", {"lens": "macro"}, "Close view of a watch, filmed with a 35mm lens, natural perspective. The hands turn. Macro lens, extreme close-up with fine detail."),
    ("A man walks. Handheld camera with small natural movements", {"camera": "handheld"}, "A man walks. Handheld camera with small natural movements."),
    ("A man walks. The camera pans slowly to the left. Macro lens, extreme close-up with fine detail.", {"camera": "still"}, "A man walks. Macro lens, extreme close-up with fine detail. Static shot, the camera does not move."),
    ("Nothing is chosen. The camera pans slowly to the left...", {}, "Nothing is chosen. The camera pans slowly to the left..."),
])
def test_the_words_for_the_choices_stand_there_once_and_the_users_own_stay(prompt, direct, wanted):
    from video_studio import plan
    once = plan.directed(prompt, plan.wishes(direct))
    assert once == wanted and plan.directed(once, plan.wishes(direct)) == once


def test_wrong_choices_are_refused_before_a_model_is_downloaded(api, monkeypatch):
    from video_studio import models
    monkeypatch.setattr(models, "installed", lambda *args, **more: False)
    assert "missing" in api("POST", "task", SHOT | {"direct": {"camera": "orbit", "lens": None}}).data
    assert refused(api("POST", "task", SHOT | {"direct": {"camera": "bogus"}}))


def test_wrong_choices_and_start_pictures_are_refused(api, tmp_path):
    picture(tmp_path / "secret.png")
    picture(tmp_path / "input/ok.png")
    (tmp_path / "input/text.png").write_bytes(b"not a picture")
    (tmp_path / "input/empty.png").write_bytes(b"")
    good = API + "media/input/ok.png"
    bodies = [SHOT | {"direct": wrong} for wrong in ("push in", ["push in"], 5, True, {"camera": "orbit "}, {"camera": 5}, {"lens": ["wide"]}, {"film": {"a": 1}}, {"light": "push in"}, [], 0, {"camera": []}, {"camera": 0}, {"camera": False}, {"nope": "x"}, {"nope": "orbit", "camera": "orbit"})]
    bodies += [SHOT | {"picture": wrong} for wrong in (SRC, API + "media/output/gone.png", API + "media/input/../secret.png", API + "media/input/..%2Fsecret.png", str(tmp_path / "secret.png"), API + "media/input/text.png", API + "media/input/empty.png", "ok.png", 5, ["x"], {"a": 1}, True)]
    bodies += [SHOT | {"picture": good, "quality": quality} for quality in ("strong", "small", "best")]
    assert [body for body in bodies if not refused(api("POST", "task", body))] == []
    assert "Standard" in api("POST", "task", bodies[-1]).data["error"]


def test_a_whole_video_starts_from_a_picture_and_keeps_to_the_choices(api, tmp_path, monkeypatch):
    from video_studio import assistant
    picture(tmp_path / "input/hero.png")
    asked = []

    async def answer(system, question, *more, **others):
        asked.append(question)
        return json.dumps({"title": "T", "look": "warm", "shots": [{"prompt": "One.", "animation": "zoom in"}, {"prompt": "Two", "animation": "zoom in"}, {"prompt": "Three"}]})
    monkeypatch.setattr(assistant, "ask", answer)
    body = {"request": "a robot", "quality": "standard", "seconds": 13, "music": False}
    made = api("POST", "create", body | {"direct": {"camera": "orbit"}, "picture": "hero.png"}).data
    assert "circles around" in asked[-1] and all(shot["prompt"].count("circles around") == 1 and shot["animation"] == "none" for shot in made["plan"]["shots"])
    starts = [node["inputs"].get("start_image") for node in made["workflow"].values() if node["class_type"] == "Wan22ImageToVideoLatent"]
    assert len(starts) == 3 and starts[0] and starts[1:] == [None, None]
    free = api("POST", "create", body).data
    assert [shot["animation"] for shot in free["plan"]["shots"]] == ["zoom in", "zoom in", "none"] and "already decided" not in asked[-1]
    for wrong in ({"picture": "../secret.png"}, {"picture": "a.wav [output]"}, {"picture": {"a": 1}}, {"direct": "orbit"}, {"picture": "hero.png", "quality": "small"}):
        assert refused(api("POST", "create", body | wrong)), wrong


def test_no_route_takes_an_address_outside_the_media_folders(api, tmp_path):
    (tmp_path / "secret.wav").write_bytes(wav())
    outside = [API + "media/output/" + path for path in ("../secret.wav", "..%2Fsecret.wav", "..%5Csecret.wav", quote(str(tmp_path / "secret.wav")), "%00.wav")]
    for stat in (False, True):
        info = api("POST", "media_info", {"srcs": [SRC, SRC + ".wav"] + outside, "stat": stat}).data["info"]
        assert info.pop(SRC)["size"] == len(wav(6)) and info == dict.fromkeys([SRC + ".wav"] + outside)  # the second one does not exist
    assert api("POST", "media_info", {"srcs": [SRC]}).data["info"][SRC]["duration"] == pytest.approx(6)
    for src in outside + ["", "x", "http://127.0.0.1:1/a.wav", "file:///" + str(tmp_path / "secret.wav")]:
        assert refused(api("POST", "task", {"kind": "upscale", "src": src, "seconds": 2})) and refused(api("POST", "cut_to_beat", BEAT | {"src": src})), src
        assert refused(api("POST", "transcript?src=" + quote(src), {"words": WORDS})) and (refused(reply := api("GET", "transcript?src=" + quote(src))) or reply.data == {"transcript": None}), src


def test_a_body_that_is_not_a_json_object_is_refused(api):
    requests = [("POST", path, body) for path in ("media_info", "projects", "backup", "transcript?src=" + SRC, "task", "cut_to_beat", "denoise", "reverse", "media_item", "saved/presets", "saved/templates") for body in BAD_BODIES]
    assert [(path[:11], body[:22], reply.status) for (_, path, body), reply in zip(requests, api.all(requests)) if not refused(reply)] == []


@pytest.mark.parametrize("path, body", [("media_info", {"srcs": [SRC], "stat": False}), ("projects", {"name": "a", "width": 64, "height": 36, "fps": 24}), ("projects", {"timeline": {"width": 64, "height": 36, "fps": 24, "clips": [{"src": "a.png [output]", "in": 0, "out": 1}]}}),
                                        ("cut_to_beat", BEAT), ("denoise", {"src": SRC, "amount": "light"}), ("media_item", {"name": "a.wav [output]"}), ("saved/presets", {"item": {"id": "fade", "name": "Fade"}})]
                         + [("task", {"kind": kind, "text": "a cat", "src": SRC, "width": 1280, "height": 720, "seconds": 2, "in": 0, "quality": "small", "language": "en"}) for kind in ("shot", "music", "voice", "subtitles", "upscale", "smooth", "cutout")],
                         ids=lambda value: value.get("kind", next(iter(value))) if isinstance(value, dict) else value[:11])
def test_junk_in_any_field_is_never_a_crash(api, tmp_path, path, body):
    Image.new("RGB", (64, 48)).save(tmp_path / "output/a.png")
    assert api("POST", path, body).status == 200
    requests = [("POST", path, junk) for junk in spoiled(body)]
    assert wrong(requests, api.all(requests, limit=4)) == []


def test_cut_to_beat_answers_with_lengths_on_the_beat(api):
    assert api("POST", "cut_to_beat", BEAT).data["lengths"] == [pytest.approx(1.25, abs=0.07), 1.4]
    for change in ({"lengths": [1.4]}, {"lengths": [1.4] * 3}, {"overlaps": [0]}, {"lengths": [-1, 1.4]}, {"fps": 0}):
        assert refused(api("POST", "cut_to_beat", BEAT | change)), change


@pytest.mark.parametrize("order", ["012", "0012", "0112", "01012", "0102", "0122", "33"])
def test_a_part_sent_twice_does_no_harm(api, tmp_path, order):
    parts = [part("a.wav", 0, 900, KEY), part("a.wav", 900, 901, KEY), part("a.wav", 901, None, KEY), part("a.wav", 0, None, KEY)]  # the last one is the whole file
    replies = [api(*parts[int(i)]) for i in order]
    assert list(files(tmp_path)) == ["input/video_studio/a.wav"]
    assert [reply.status for reply in replies] == [200] * len(order) and api("GET", replies[-1].data["src"]).data == wav()


def test_a_part_that_arrives_twice_at_once_or_not_at_all(api, tmp_path):
    api.all([part("a.wav", 0, 900, KEY)] * 5, limit=5)
    assert refused(api(*part("a.wav", 901, None, KEY))) and refused(api(*part("b.wav", 900))) and "input/video_studio/a.wav" not in files(tmp_path)
    assert api("GET", api(*part("a.wav", 900, None, KEY)).data["src"]).data == wav()


@pytest.mark.parametrize("name", ["Отпуск é 日本 🎬.wav", "my clip (1) 100% #1.wav", "../../evil.wav", "..\\..\\evil.wav", "C:\\evil.wav", "C:evil.wav", "/evil.wav", "CON.wav", "nul.wav", "com1.x.wav",
                                  "a:b.wav", "a\0b.wav", "a\nb.wav", '<>|"?*.wav', "x" * 500 + ".wav", "日" * 200 + ".wav", "A.SVG"])
def test_an_uploaded_name_is_cleaned_and_the_file_opens(api, tmp_path, name):
    src = api(*part(name)).data["src"]
    assert src.startswith(API + "media/input/video_studio/") and api("GET", src).data == wav()
    [(folder, saved)] = [path.rsplit("/", 1) for path in files(tmp_path)]
    assert folder == "input/video_studio" and len(saved.encode()) <= 255  # Linux, where the Colab notebook runs, allows no longer name


def test_only_media_can_be_uploaded(api, tmp_path):
    names = ["", ".", "..", "a", "a.exe", "a.wav.exe", "a.html", "a.wav.html", "a.json", "a.js", "a.py", "a.txt", "a.wav:$DATA", "a.html\0"]
    assert [name for name in names if not refused(api(*part(name)))] == [] and files(tmp_path) == {}


def test_an_upload_never_replaces_a_file(api, tmp_path):
    (tmp_path / "input/video_studio").mkdir()
    (tmp_path / "input/video_studio/a.wav").write_bytes(b"old")
    sounds = [wav() + bytes([i]) for i in range(8)]  # one name eight times, all at once; for Windows a.wav and A.WAV are the same
    replies = api.all([part(name, data=sound) for name, sound in zip(["a.wav", "A.WAV"] * 4, sounds)], limit=8)
    assert [api("GET", reply.data["src"]).data for reply in replies] == sounds
    assert (tmp_path / "input/video_studio/a.wav").read_bytes() == b"old" and len(files(tmp_path)) == 9


@pytest.mark.parametrize("query", [f"id={key}&name=a.wav&offset=0" for key in ("", "x", "..%2Fx", "..%2F..%2F..%2Fx", "%00", "urn:uuid:" + KEY, f"%7B{KEY}%7D")] + ["", "name=a.wav&offset=0", f"id={KEY}&offset=0"]
                         + [f"id={KEY}&name=a.wav&offset={n}" for n in ("", "-1", "x", "1.5", "nan", "1e3", "9" * 30, "9" * 5000, "%00")])
def test_a_wrong_upload_address_does_no_harm(api, tmp_path, query):
    reply = api("POST", f"upload?{query}&last=1", wav())
    assert refused(reply) and files(tmp_path) == {} or reply.status == 200 and files(tmp_path) == {"input/video_studio/a.wav": wav()}


def test_a_save_needs_a_higher_revision(api):
    key, project = new_project(api, "Müller 日本 🎬")
    assert project["name"] == "Müller 日本 🎬" and api("PUT", f"projects/{key}", project | {"revision": 7}).status == 200
    assert [api("PUT", f"projects/{key}", project | {"revision": old}).status for old in (7, 6, 0, -1)] == [409] * 4
    for junk in (None, "99", "x", [], [99], {}, float("nan"), float("inf")):
        assert refused(api("PUT", f"projects/{key}", project | {"revision": junk}), 409) and api("GET", f"projects/{key}").data == project | {"revision": 7}, junk


def test_of_two_saves_at_once_one_wins(api):
    key, project = new_project(api)
    replies = api.all([("PUT", f"projects/{key}", project | {"revision": 2, "name": f"tab {i}"}) for i in range(10)], limit=10)
    assert [f"tab {i}" for i, reply in enumerate(replies) if reply.status == 200] == [api("GET", f"projects/{key}").data["name"]] and sum(reply.status == 409 for reply in replies) == 9
    api.all([("PUT", f"projects/{key}", project | {"revision": n, "name": "x" * n * 1000}) for n in (5, 12, 3, 9, 4, 11, 7)], limit=7)
    assert api("GET", f"projects/{key}").data == project | {"revision": 12, "name": "x" * 12000}


def test_a_file_is_on_the_disk_before_it_replaces_the_old_one(tmp_path, monkeypatch):
    """A power cut once left a cast of nothing but zeros: the new name was there already, and the text was not."""
    from video_studio import project
    done, path, data = [], tmp_path / "project.json", {"title": "Zoë", "clips": [1, 2]}
    sync, replace = os.fsync, os.replace
    monkeypatch.setattr(project.os, "fsync", lambda file: (sync(file), done.append(os.fstat(file).st_size)))
    monkeypatch.setattr(project.os, "replace", lambda old, new: (done.append("replaced"), replace(old, new)))
    project.write_json(str(path), data)
    assert done == [path.stat().st_size, "replaced"] and json.loads(path.read_text(encoding="utf-8")) == data


def test_a_failed_save_never_damages_the_project(api, tmp_path):
    key, project = new_project(api)
    before, big = files(tmp_path), json.dumps(project | {"revision": 9, "name": "x" * (50 << 20)}).encode()

    async def in_pieces():  # without a Content-Length
        yield big
    results = {str(body)[:25]: (refused(api("PUT", f"projects/{key}", body)), files(tmp_path) == before) for body in BAD_BODIES + [json.dumps(project | {"revision": 9})[:-5].encode(), big, in_pieces()]}
    assert {body: result for body, result in results.items() if result != (True, True)} == {}


def test_a_wrong_type_never_breaks_the_project_or_the_list(api):
    key, project = new_project(api)
    full = {field: project[field] for field in ("name", "width", "fps", "markers")} | {"media": [{"id": "m", "src": SRC}], "clips": [{"id": "c", "start": 0, "props": {}}], "tracks": []}
    requests = [request for n, junk in enumerate(spoiled(full), 2) for request in (("PUT", f"projects/{key}", project | junk | {"revision": n}), ("GET", f"projects/{key}"), ("GET", "projects"))]
    replies = api.all(requests)
    assert all(key in [item["id"] for item in reply.data] for reply in replies[2::3])
    assert [str(requests[i - 1][2])[:300] for i in range(1, len(replies), 3) if replies[i].status != 200] == [] and wrong(requests, replies) == []


@pytest.mark.parametrize("content", ["", "{", "[]", "5", "null", '{"clips": 5}', '{"name": null, "clips": null}', "[" * 200000, "\udcff"], ids=lambda content: ascii(content[:20]))
def test_one_damaged_file_does_not_hide_the_other_projects(api, tmp_path, content):
    good, _ = new_project(api)
    next(tmp_path.rglob(good + ".json")).with_name("broken.json").write_text(content, "utf-8", "surrogateescape")
    shown = api("GET", "projects")
    assert shown.status == 200 and good in [item["id"] for item in shown.data]
    assert (reply := api("GET", "projects/broken")).status == 200 or refused(reply, 404)


@pytest.mark.parametrize("key", ["..%2Fsecret", "..%5Csecret", "%2e%2e%2fsecret", "%252e%252e%252fsecret", ".%2Fx%2F..%2F..%2Fsecret", "{path}", "..", "%2e%2e", "CON", "nul", "a%00", "x:y", "%C3%A9", "a.json", "..%2Fsecret.json", "x" * 5000])
def test_a_project_key_never_leaves_the_folder(api, tmp_path, key):
    good, project = new_project(api)
    secret = next(tmp_path.rglob(good + ".json")).parents[1] / "secret.json"
    secret.write_text(json.dumps(project | {"name": "SECRET"}))
    before, address = files(tmp_path), "projects/" + key.format(path=quote(str(secret.with_suffix("")), safe=""))
    for reply in (api("GET", address), api("PUT", address, project | {"revision": 99}), api("POST", "backup", {"id": URL("/" + address, encoded=True).path[10:]})):
        assert refused(reply, 404, 405) and "SECRET" not in str(reply.data)
    assert files(tmp_path) == before


def test_backup_keeps_a_copy_that_the_list_does_not_show(api, tmp_path):
    key, project = new_project(api)
    assert api("POST", "backup", {"id": key}).status == 200 and [json.loads(data) for data in files(tmp_path).values()] == [project] * 2
    assert len(api("GET", "projects").data) == 1 and api("GET", "projects/none").status == 404
    assert [junk for junk in JUNK + ["none", [key], {"id": key}] if not refused(api("POST", "backup", {"id": junk}), 404)] == []


def test_a_transcript_belongs_to_one_state_of_one_file(api, tmp_path):
    mine, other = [f"transcript?src={API}media/{folder}/{quote(quote('é #1.wav'))}" for folder in ("output", "input")]
    for folder in ("output", "input"):
        (tmp_path / folder / "é #1.wav").write_bytes(wav())
    assert api("POST", mine, {"words": WORDS}).status == 200 and api("GET", mine).data["transcript"]["words"] == WORDS
    assert api("GET", other).data == {"transcript": None}  # another file with the same name
    (tmp_path / "output/é #1.wav").write_bytes(wav(0.2))
    assert api("GET", mine).data == {"transcript": None}


def test_junk_never_damages_a_transcript(api):
    path, good = "transcript?src=" + SRC, {"words": WORDS}
    requests = [request for junk in spoiled({"words": WORDS[1:]}) for request in (("POST", path, good), ("POST", path, junk), ("GET", path))]
    replies = api.all(requests)
    lost = [ascii(requests[i][2]) for i in range(1, len(replies), 3) if refused(replies[i]) and replies[i + 1].data != {"transcript": good}]
    assert (lost, wrong(requests, replies)) == ([], [])


def test_the_library_lists_the_files_in_subfolders_and_no_texts(api):
    folder = pathlib.Path(__file__).resolve().parents[1] / "editor" / "library" / "sfx"
    sounds = api("GET", "library_list/sfx").data
    assert sorted(sound["rel"] for sound in sounds) == sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*.mp3")) and len(sounds) == 30
    for name in ("sfx", "elements", "fonts", "svg"):
        for file in api("GET", "library_list/" + name).data:
            assert not file["name"].endswith((".md", ".txt")) and len(api("GET", file["src"]).data) == file["size"], file


def test_the_library_lists_only_its_own_folders(api):
    fonts = api("GET", "library_list/fonts").data
    assert fonts and len(api("GET", fonts[0]["src"]).data) == fonts[0]["size"]
    for folder in ("..", "%2e%2e", "..%2F..%2Ftests", "fonts%2F..%2F..", "fonts%5C..%5C..", "C:%5C", "%2F", "%00", "CON", "%C3%A9", "", "fonts%00"):
        assert refused(api("GET", "library_list/" + folder), 404), folder
    for path in ("..%2F..%2Fmodels.py", "%2e%2e/%2e%2e/models.py", "..%5C..%5Cmodels.py"):
        assert api("GET", "/video_studio/library/" + path).status in (400, 403, 404), path


# ---------- a file that a node saved, by its name ----------

def test_a_saved_file_is_found_again_by_the_name_the_node_gave_it(api, tmp_path):
    (tmp_path / "output/video_studio").mkdir()
    (tmp_path / "output/video_studio/é 1.wav").write_bytes(wav(2))
    item = json.loads(api("POST", "media_item", {"name": "video_studio/é 1.wav [output]"}).data["video_studio_media"][0])
    assert (item["kind"], item["name"], item["duration"]) == ("audio", "é 1.wav", pytest.approx(2)) and api("GET", item["src"]).data == wav(2)


def test_only_a_file_of_the_media_folders_is_found_by_name(api, tmp_path):
    (tmp_path / "secret.wav").write_bytes(wav())
    (tmp_path / "output/notes.txt").write_text("private")
    names = ["../secret.wav [output]", "..\\secret.wav [output]", str(tmp_path / "secret.wav"), f"{tmp_path / 'secret.wav'} [output]", "//localhost/c$/a.wav [output]", "\\\\localhost\\c$\\a.wav [output]", "notes.txt [output]", "gone.wav [output]", "[output]", ""]
    assert [name for name in names if not refused(api("POST", "media_item", {"name": name}))] == []


# ---------- noise reduction ----------

def test_a_cleaned_copy_is_made_once_for_each_strength_and_state_of_the_file(api, tmp_path):
    first, again, strong = api.all([("POST", "denoise", {"src": SRC, "amount": amount}) for amount in ("light", "light", "strong")])
    assert first.status == 200 and first.data == again.data and first.data["src"] != strong.data["src"]
    assert first.data["duration"] == pytest.approx(6) and first.data["channels"] == 1 and first.data["name"].startswith("a (light")
    made = files(tmp_path)
    assert len(made) == 2 and (tmp_path / "output/a.wav").read_bytes() == wav(6)  # the original stays as it was
    assert api("GET", first.data["src"]).data in made.values()
    (tmp_path / "output/a.wav").write_bytes(wav(3))
    assert api("POST", "denoise", {"src": SRC, "amount": "light"}).data["duration"] == pytest.approx(3) and len(files(tmp_path)) == 3


def test_two_equal_requests_at_once_give_one_good_file(api, tmp_path):
    replies = api.all([("POST", "denoise", {"src": SRC, "amount": "medium"})] * 6, limit=6)
    assert {reply.status for reply in replies} == {200} and len({reply.data["src"] for reply in replies}) == 1 and len(files(tmp_path)) == 1


def test_noise_reduction_refuses_what_it_cannot_do_and_leaves_nothing_behind(api, tmp_path):
    (tmp_path / "secret.wav").write_bytes(wav())
    (tmp_path / "output/broken.wav").write_bytes(b"RIFF" + b"\0" * 60)
    Image.new("RGB", (8, 8)).save(tmp_path / "output/a.png")
    before = files(tmp_path)
    bad = [{"src": SRC, "amount": "all"}, {"src": SRC, "amount": 5}, {"amount": "light"}] + [{"src": f"{API}media/{path}", "amount": "light"} for path in ("output/../../secret.wav", "output/%2e%2e/%2e%2e/secret.wav", "output/broken.wav", "output/a.png", "output/gone.wav", "elsewhere/a.wav")]
    assert [body for body in bad if not refused(api("POST", "denoise", body))] == [] and files(tmp_path) == before


# ---------- the user's own presets and templates ----------

def test_own_presets_and_templates_are_kept_apart_and_replaced_by_id(api, tmp_path):
    assert api("GET", "saved/presets").data == [] == api("GET", "saved/templates").data
    for kind, name in (("presets", "One"), ("presets", "Two"), ("templates", "One")):
        assert api("POST", f"saved/{kind}", {"item": {"id": "same", "name": name, "keys": {"x": [0, 1.5]}}}).data["name"] == name
    assert api("GET", "saved/presets").data == [{"id": "same", "name": "Two", "keys": {"x": [0, 1.5]}}]
    assert [item["name"] for item in api("GET", "saved/templates").data] == ["One"] and len(files(tmp_path)) == 2


@pytest.mark.parametrize("key", ["मेरो शीर्षक", "日本", "../../evil", "a/b", "a\\b", "con", "nul", "A B", ".", "x" * 100, "a\0b", "aux.txt"])
def test_any_id_gives_a_file_inside_its_folder(api, tmp_path, key):
    item = {"id": key, "name": "My own"}
    reply = api("POST", "saved/templates", {"item": item})
    assert reply.status == 200 and api("GET", "saved/templates").data == [item]
    assert [name for name in files(tmp_path) if not re.fullmatch(r"output/video_studio/templates/template-[a-z0-9-]+\.json", name)] == [] and (tmp_path / reply.data["file"]).is_file()


def test_saving_needs_a_known_list_and_a_name(api, tmp_path):
    good = {"id": "a", "name": "A"}
    for kind in ("projects", "..", "%2e%2e", "presets%2f..", "Presets"):
        assert refused(api("POST", f"saved/{kind}", {"item": good}), 404, 405) and refused(api("GET", f"saved/{kind}"), 404, 405), kind
    bad = [None, [], "a", {}, {"id": "a"}, {"name": "A"}, good | {"name": ""}, good | {"id": ""}, good | {"name": 5}, good | {"id": ["a"]}, good | {"name": "x" * 101}, good | {"id": "x" * 101}, good | {"id": "\ud800"}, good | {"name": "\ud800"}]
    assert [item for item in bad if not refused(api("POST", "saved/presets", {"item": item}))] == [] and files(tmp_path) == {}


def test_a_damaged_preset_does_not_hide_the_others(api, tmp_path):
    api("POST", "saved/presets", {"item": {"id": "good", "name": "Good"}})
    for number, content in enumerate((b"", b"{", b"\xff\xfe", b"[" * 200000)):
        (tmp_path / f"output/video_studio/presets/preset-{number}.json").write_bytes(content)
    assert [item["name"] for item in api("GET", "saved/presets").data] == ["Good"]
