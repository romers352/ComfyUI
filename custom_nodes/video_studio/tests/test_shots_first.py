"""A video is planned, looked at and changed, and only then made. Files keep the workflow they were made with."""
import io
import json
from types import SimpleNamespace

import av
import numpy as np
import pytest
import torch
from PIL import Image
from PIL.PngImagePlugin import PngInfo

import folder_paths
from comfy.cli_args import args
from test_api import API, api, picture, refused, spoiled, wrong  # noqa: F401  the fixture and helpers of the other routes
from test_workflow import comfy, validate  # noqa: F401
from video_studio import plan, recipes

SHOTS = [{"prompt": "A robot wakes up", "transition": "none", "animation": "zoom in", "caption": "Mars", "voice": "It is morning.", "seconds": 4}, {"prompt": "It finds a flower", "transition": "fade", "animation": "none", "caption": "", "voice": "", "seconds": 4}]
PLAN = {"title": "Robot", "look": "warm", "music": "piano", "shots": SHOTS}
VIDEO = {"request": "a robot", "quality": "standard", "shape": "landscape", "seconds": 8, "music": False}


@pytest.fixture
def model(monkeypatch):
    """The words that the model gets; it answers with PLAN."""
    from video_studio import assistant
    asked = []

    async def answer(system, question, *more, **others):
        asked.append(question)
        return json.dumps(PLAN)
    monkeypatch.setattr(assistant, "ask", answer)
    return asked


def prompts(workflow, kind="CLIPTextEncode"):
    return [node["inputs"]["text"] for node in workflow.values() if node["class_type"] == kind and node["_meta"]["title"] != "Avoid"]


def test_a_plan_is_shown_without_the_directors_words_and_made_with_them_once(api, model):  # noqa: F811
    direct = {"camera": "orbit", "film": "35mm film"}
    found = api("POST", "plan", VIDEO | {"direct": direct}).data
    assert "workflow" not in found and found["size"] == [1280, 704] and "circles around" in model[-1]
    assert api("GET", "config").data["qualities"]["standard"]["sizes"]["landscape"] == [1280, 704], "the page needs it when another model is chosen after the planning"
    assert [shot["prompt"] for shot in found["plan"]["shots"]] == ["A robot wakes up", "It finds a flower"]
    made = api("POST", "create", VIDEO | {"direct": direct, "plan": found["plan"]}).data
    assert len(model) == 1, "the model is not asked again"
    assert all(text.count("circles around") == 1 and text.count("35mm film") == 1 for text in prompts(made["workflow"]))
    again = api("POST", "create", VIDEO | {"direct": direct, "plan": made["plan"]}).data
    assert prompts(again["workflow"]) == prompts(made["workflow"])


def test_what_is_made_is_what_the_page_shows(api, model):  # noqa: F811
    shots = [SHOTS[1] | {"prompt": "It finds é a \"flower\"", "voice": "Look!"}, {"prompt": "A new shot", "seconds": 4}, SHOTS[0], {"prompt": "  ", "voice": "never said"}]
    made = api("POST", "create", VIDEO | {"voice": "Zoey", "plan": PLAN | {"shots": shots}}).data
    workflow = made["workflow"]
    assert model == [] and prompts(workflow) == ["It finds é a \"flower\"", "A new shot", "A robot wakes up"]
    assert prompts(workflow, "VideoStudioSpeak") == ["Look!", "It is morning."]
    timeline = json.loads(next(node["inputs"]["timeline"] for node in workflow.values() if node["class_type"] == "VideoStudioTimeline"))
    assert [clip["prompt"] for clip in timeline["clips"]] == prompts(workflow) and [(title["text"], title["shot"]) for title in timeline["titles"]] == [("Mars", 2)]


def test_every_shot_starts_from_its_own_picture(api, model, tmp_path):  # noqa: F811
    picture(tmp_path / "output/video_studio/drawing é.png")
    picture(tmp_path / "input/hero.png")
    found = api("POST", "plan", VIDEO | {"picture": "hero.png"}).data["plan"]
    assert [shot.get("picture") for shot in found["shots"]] == [API + "media/input/hero.png", None]
    found["shots"][1]["picture"] = API + "media/output/video_studio/drawing%20%C3%A9.png"
    workflow = api("POST", "create", VIDEO | {"plan": found}).data["workflow"]
    starts = [node["inputs"]["start_image"][0] for node in workflow.values() if node["class_type"] == "Wan22ImageToVideoLatent"]
    assert [workflow[workflow[start]["inputs"]["image"][0]]["inputs"]["image"] for start in starts] == ["hero.png [input]", "video_studio/drawing é.png [output]"]
    found["shots"].reverse()
    workflow = api("POST", "create", VIDEO | {"plan": found}).data["workflow"]
    assert [node["inputs"]["image"] for node in workflow.values() if node["class_type"] == "LoadImage"] == ["video_studio/drawing é.png [output]", "hero.png [input]"]
    assert refused(api("POST", "create", VIDEO | {"plan": found, "quality": "small"})), "this model cannot start from a picture"
    for bad in ("hero.png", API + "media/input/gone.png", API + "media/input/..%2Fhero.png", "http://127.0.0.1:1/x.png", 5, {"a": 1}):
        assert refused(api("POST", "create", VIDEO | {"plan": PLAN | {"shots": [SHOTS[0] | {"picture": bad}]}})), bad


@pytest.mark.parametrize("wrong_plan", [
    5, "x", [], {}, {"shots": []}, {"shots": "x"}, {"shots": {"prompt": "a"}}, {"shots": ["a"]}, {"shots": [SHOTS[0], None]}, {"shots": [{"prompt": "  ", "seconds": 4}]}, {"shots": [{"prompt": 5, "seconds": 4}]}, {"shots": [{"prompt": "a"}]},
    {"shots": [SHOTS[0]] * 41}, {"shots": [SHOTS[0]] * 35}, *({"shots": [SHOTS[0] | {"seconds": seconds}]} for seconds in (0, -1, 0.5, 5.1, 1e9, "4", None, True, [4])),
])
def test_a_plan_that_no_page_can_have_made_is_refused(api, model, wrong_plan):  # noqa: F811
    assert refused(api("POST", "create", VIDEO | {"plan": wrong_plan})) and model == []


def test_junk_anywhere_in_a_plan_is_never_a_crash(api, model):  # noqa: F811
    for path, body in (("create", VIDEO | {"plan": PLAN | {"shots": SHOTS[:1]}}), ("plan", VIDEO), ("task", {"kind": "picture", "text": "a cat", "width": 1280, "height": 720, "quality": "small"})):
        assert api("POST", path, body).status == 200
        requests = [("POST", path, junk) for junk in spoiled(body)]
        assert wrong(requests, api.all(requests, limit=4)) == []


def test_what_a_plan_leaves_out_gets_a_safe_value():
    made = plan.checked_plan({"music": None, "shots": [{"prompt": "a\nb", "caption": None, "seconds": 2, "extra": "x"}]}, 5)
    assert made["look"] == "none" and made["title"] and made["music"] and made["shots"] == [{"prompt": "a b", "transition": "dissolve", "animation": "none", "caption": "", "voice": "", "seconds": 2}]


@pytest.mark.parametrize("change", [{"title": 5}, {"music": ["x"]}, {"look": "constructor"}, {"look": []}, *({"shots": [SHOTS[0] | odd]} for odd in ({"transition": "../x"}, {"transition": {}}, {"animation": "spin"}, {"animation": 5}, {"caption": 5}, {"voice": True}, {"prompt": ["a"]})), {"shots": [SHOTS[0], SHOTS[1] | {"seconds": "3"}]}])
def test_wrong_types_and_unknown_names_in_a_plan_are_refused(api, model, change):  # noqa: F811
    assert refused(api("POST", "create", VIDEO | {"plan": PLAN | change})) and model == []


def test_the_words_on_the_screen_keep_the_lines_of_the_user():
    lines = [plan.checked_plan({"shots": [{"prompt": "a", "seconds": 2, "caption": caption}]}, 5)["shots"][0]["caption"] for caption in (" Two \r\n\n  lines\there", "\n", "x" * 150 + "\n" + "y" * 150)]
    assert lines == ["Two\nlines here", "", "x" * 150 + "\n" + "y" * 49]


@pytest.mark.parametrize("quality", list(recipes.QUALITIES))
def test_a_drawing_is_the_shortest_video_of_the_same_model(comfy, quality):  # noqa: F811
    drawing, shot = recipes.picture_workflow("a cat", quality, 720, 1280, 7), recipes.shot_workflow("a cat", quality, 720, 1280, 5, 7)
    valid, error, _, node_errors = validate(comfy[0], drawing)
    assert valid and not node_errors, (error, node_errors)
    kinds = [node["class_type"] for node in drawing.values()]
    assert "CreateVideo" not in kinds and kinds.count("VideoStudioSave") == 1
    lengths = [node["inputs"]["length"] for node in drawing.values() if "length" in node["inputs"]]
    assert lengths == ([9] if quality == "sound" else [1])
    sizes = [[(node["inputs"]["width"], node["inputs"]["height"]) for node in workflow.values() if "length" in node["inputs"]] for workflow in (drawing, shot)]
    assert sizes[0] == sizes[1] and sizes[0][0][0] < sizes[0][0][1]


@pytest.mark.parametrize("quality", ["standard", "sound"])
def test_a_video_with_a_picture_for_every_shot_is_valid(comfy, quality, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(folder_paths, "input_directory", str(tmp_path))
    for name in ("a.png", "b.png"):
        picture(tmp_path / name)
    made = plan.checked_plan(PLAN | {"shots": [SHOTS[0] | {"picture": "a.png"}, SHOTS[1], SHOTS[1] | {"picture": "b.png"}]}, 5)
    workflow = recipes.build_workflow(made, quality, "square", True, 7)
    valid, error, _, node_errors = validate(comfy[0], workflow)
    assert valid and not node_errors, (error, node_errors)


# ---------- the workflow in a file ----------

FLOW, PROMPT = {"nodes": [{"id": 1, "type": "é"}], "links": []}, {"1": {"class_type": "KSampler", "inputs": {"seed": 5}}}
SRC = API + "media/output/"


def film(path, **metadata):
    options = {"movflags": "use_metadata_tags"} if path.suffix in (".mp4", ".mov") else {}
    with av.open(str(path), "w", options=options) as out:
        out.metadata.update({key: json.dumps(value) for key, value in metadata.items()})
        stream = out.add_stream("libvpx-vp9" if path.suffix == ".webm" else "h264", rate=24)
        stream.width, stream.height, stream.pix_fmt = 64, 36, "yuv420p"
        for packet in (*stream.encode(av.VideoFrame.from_ndarray(np.zeros((36, 64, 3), np.uint8), format="rgb24")), *stream.encode()):
            out.mux(packet)


def test_the_workflow_in_a_file_is_found(api, tmp_path):  # noqa: F811
    folder = tmp_path / "output"
    info = PngInfo()
    info.add_text("prompt", json.dumps(PROMPT))
    info.add_text("workflow", json.dumps(FLOW))
    Image.new("RGB", (8, 8)).save(folder / "both é.png", pnginfo=info)
    exif = Image.new("RGB", (8, 8)).getexif()
    exif[0x0110], exif[0x010F] = "prompt:" + json.dumps(PROMPT), "workflow:" + json.dumps(FLOW)
    Image.new("RGB", (8, 8)).save(folder / "c.webp", exif=exif)
    for name in ("d.mp4", "e.webm", "f.mkv"):
        film(folder / name, workflow=FLOW, prompt=PROMPT)
    film(folder / "g.mp4", prompt=PROMPT)
    for name in ("both%20%C3%A9.png", "c.webp", "d.mp4", "e.webm", "f.mkv"):
        assert api("POST", "workflow", {"src": SRC + name}).data == {"workflow": FLOW}, name
    assert api("POST", "workflow", {"src": SRC + "g.mp4"}).data == {"prompt": PROMPT}


def test_a_file_without_a_sound_workflow_is_named(api, tmp_path):  # noqa: F811
    folder = tmp_path / "output"
    picture(folder / "plain.png")
    film(folder / "plain.mp4")
    for name, texts in {"text": {"workflow": "x"}, "list": {"workflow": "[1]"}, "empty": {"workflow": "{}", "prompt": "{}"}, "odd": {"prompt": '{"a": 5}'}, "deep": {"workflow": '{"a":' * 9000}}.items():
        info = PngInfo()
        for key, text in texts.items():
            info.add_text(key, text)
        Image.new("RGB", (8, 8)).save(folder / f"{name}.png", pnginfo=info)
    (folder / "damaged.png").write_bytes(b"\x89PNG")
    (folder / "damaged.mp4").write_bytes(b"x" * 99)
    (folder / "drawing.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    for name in ("plain.png", "plain.mp4", "text.png", "list.png", "empty.png", "odd.png", "deep.png", "damaged.png", "damaged.mp4", "drawing.svg", "a.wav", "gone.png"):
        assert refused(api("POST", "workflow", {"src": SRC + name})), name
    (tmp_path / "secret.png").write_bytes((folder / "text.png").read_bytes())
    for src in (None, 5, "", "x", str(tmp_path / "secret.png"), SRC + "../secret.png", SRC + "..%2Fsecret.png", "file:///" + str(tmp_path / "secret.png")):
        assert refused(api("POST", "workflow", {"src": src})), src


def test_a_workflow_with_nan_can_be_read_by_a_page(api, tmp_path):  # noqa: F811
    info = PngInfo()
    info.add_text("prompt", '{"1": {"class_type": "A", "inputs": {}, "is_changed": [NaN, 1e999, -1e999, 0.5]}}')
    Image.new("RGB", (8, 8)).save(tmp_path / "output/nan.png", pnginfo=info)
    assert api("POST", "workflow", {"src": SRC + "nan.png"}).data["prompt"]["1"]["is_changed"] == [None, None, None, 0.5]


def test_the_workflow_in_moving_pngs_drawings_and_very_large_pictures_is_found(api, tmp_path):  # noqa: F811
    from comfy_api.latest._ui import ImageSaveHelper
    from comfy_extras.nodes_images import SaveSVGNode
    hidden = SimpleNamespace(prompt=PROMPT, extra_pnginfo={"workflow": FLOW})
    folder = tmp_path / "output"
    Image.new("RGB", (8, 8)).save(folder / "moving.png", save_all=True, append_images=[Image.new("RGB", (8, 8), "red")], pnginfo=ImageSaveHelper._create_animated_png_metadata(SimpleNamespace(hidden=hidden)))
    svg = SimpleNamespace(data=[io.BytesIO(b"<svg xmlns='http://www.w3.org/2000/svg'><style><![CDATA[ a{} ]]></style></svg>")])
    name = type("Save", (SaveSVGNode,), {"hidden": hidden}).execute(svg, "drawn").ui["images"][0]["filename"]
    info = PngInfo()
    info.add_text("workflow", json.dumps(FLOW))
    Image.new("1", (20000, 20000)).save(folder / "large.png", pnginfo=info)
    for name in ("moving.png", name, "large.png"):
        assert api("POST", "workflow", {"src": SRC + name}).data == {"workflow": FLOW}, name


def test_broken_chunks_and_drawings_are_no_crash(api, tmp_path):  # noqa: F811
    start = b"\x89PNG\r\n\x1a\n"
    for name, data in {"a.png": start + b"\xff\xff\xff\xffcomf", "b.png": start + b"\0\0\0\x05comfab", "c.png": start + b"\0\0", "d.svg": b"<metadata><![CDATA[", "e.svg": b"<metadata><![CDATA[[1]]]>", "f.svg": b"\xff\xfe", "g.svg": b"<metadata><![CDATA[" * 200_000}.items():
        (tmp_path / "output" / name).write_bytes(data)
        assert refused(api("POST", "workflow", {"src": SRC + name})), name


def test_a_file_that_is_gone_is_called_gone(api):  # noqa: F811
    assert "gone" in str(api("POST", "workflow", {"src": SRC + "gone.mp4"}).data)


@pytest.mark.parametrize("off", [False, True])
def test_what_our_nodes_save_keeps_its_workflow_unless_that_is_switched_off(api, tmp_path, monkeypatch, off):  # noqa: F811
    from comfy_api.latest import InputImpl, Types
    from video_studio import nodes
    monkeypatch.setattr(args, "disable_metadata", off)
    hidden = SimpleNamespace(prompt=PROMPT, extra_pnginfo={"workflow": FLOW})
    video = InputImpl.VideoFromComponents(Types.VideoComponents(images=torch.zeros(4, 36, 64, 3), frame_rate=24))
    sound = {"waveform": torch.zeros(1, 2, 4800), "sample_rate": 48000}
    for media in (video, sound, torch.zeros(3, 36, 64, 3)):
        node = type("Save", (nodes.VideoStudioSave,), {"hidden": hidden})
        made = json.loads(node.execute(media, "mine").ui["video_studio_media"][0])
        reply = api("POST", "workflow", {"src": made["src"]})
        assert refused(reply) if off else reply.data == {"workflow": FLOW}, made["src"]
    shot = made["src"].removeprefix(SRC)
    monkeypatch.setattr(nodes.VideoStudioClipTool, "_smooth", classmethod(lambda cls: lambda images: images))
    monkeypatch.setattr(nodes.VideoStudioClipTool, "_cutout", classmethod(lambda cls: lambda images: torch.cat([images, torch.ones_like(images[..., :1])], -1)))
    for tool in ("smooth", "cutout"):  # what makes a clip better keeps how it was made, too
        film(tmp_path / "output/old.mp4")
        better = json.loads(type("Tool", (nodes.VideoStudioClipTool,), {"hidden": hidden}).execute("old.mp4 [output]", tool, 0, 0).ui["video_studio_media"][0])
        reply = api("POST", "workflow", {"src": better["src"]})
        assert refused(reply) if off else reply.data == {"workflow": FLOW}, tool
    film(tmp_path / "output/loaded.mp4", workflow={"nodes": ["of the loaded video"]}, prompt={"9": {"class_type": "Old"}})
    node = type("Save", (nodes.VideoStudioSave,), {"hidden": SimpleNamespace(prompt=PROMPT, extra_pnginfo=None)})  # run without a canvas
    made = json.loads(node.execute(InputImpl.VideoFromFile(str(tmp_path / "output/loaded.mp4")), "again").ui["video_studio_media"][0])
    reply = api("POST", "workflow", {"src": made["src"]})
    assert refused(reply) if off else reply.data == {"prompt": PROMPT}
    assert "/video_studio/clip_" in json.loads(node.execute(video, " ").ui["video_studio_media"][0])["src"], "a name that was left empty"
    timeline = json.dumps({"width": 64, "height": 36, "fps": 24, "clips": [{"src": f"{shot} [output]", "in": 0, "out": 0.5}]})
    node = type("Film", (nodes.VideoStudioTimeline,), {"hidden": hidden})
    name = node.execute(timeline, "film").ui["images"][0]["filename"]
    reply = api("POST", "workflow", {"src": f"{SRC}video_studio/{name}"})
    assert refused(reply) if off else reply.data == {"workflow": FLOW}
