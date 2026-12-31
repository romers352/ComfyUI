"""Workflows and node edits, checked by ComfyUI's own validation with every built-in node loaded."""
import asyncio
import os
import random
from enum import Enum
from types import SimpleNamespace

import pytest
from aiohttp import web

import execution
import folder_paths
import nodes
from video_studio import models, plan, recipes


@pytest.fixture(scope="module")
def comfy():
    from server import PromptServer
    with pytest.MonkeyPatch.context() as patch:
        real = folder_paths.get_filename_list
        listed = {}
        for quality in models.QUALITY_FILES:
            for folder, _, path in models.files_for(quality):
                listed.setdefault(folder, set()).add(os.path.basename(path))
        patch.setattr(folder_paths, "get_filename_list", lambda folder: sorted(listed.get(folder, set())) or real(folder))
        loop = asyncio.new_event_loop()
        patch.setattr(PromptServer, "instance", SimpleNamespace(number=0, routes=web.RouteTableDef()), raising=False)
        loop.run_until_complete(nodes.init_extra_nodes(init_custom_nodes=False, init_api_nodes=False))
        from video_studio import assistant, nodes as studio
        for cls in (studio.VideoStudioSave, studio.VideoStudioTimeline, studio.VideoStudioSpeak, studio.VideoStudioTranscribe, studio.VideoStudioClipTool):
            patch.setitem(nodes.NODE_CLASS_MAPPINGS, cls.GET_SCHEMA().node_id, cls)
        yield loop, assistant
        loop.close()


def validate(loop, workflow):
    return loop.run_until_complete(execution.validate_prompt("test", workflow, None))


def make_plan(shots):
    reply = '{"look": "warm", "shots": [' + ",".join(['{"prompt": "a \\"quoted\\" cat", "transition": "fade", "animation": "zoom in", "caption": "Hi"}'] * shots) + "]}"
    return plan.clean_plan(reply, "cat", shots * 4.5 + 0.5, 5)[0]


@pytest.mark.parametrize("music", [True, False])
@pytest.mark.parametrize("shape", ["landscape", "portrait", "square"])
@pytest.mark.parametrize("quality", list(recipes.QUALITIES))
def test_every_workflow_is_valid(comfy, quality, shape, music):
    made = make_plan(3)
    workflow = recipes.build_workflow(made, quality, shape, music, 7)
    valid, error, _, node_errors = validate(comfy[0], workflow)
    assert valid and not node_errors, (error, node_errors)
    kinds = [node["class_type"] for node in workflow.values()]
    assert kinds.count("VideoStudioTimeline") == 1 and kinds.count("VideoStudioSave") == 3 + music and kinds.count("CreateVideo") == 3
    for node in workflow.values():
        if "length" in node["inputs"]:
            assert (node["inputs"]["length"] - 1) % recipes.QUALITIES[quality]["step"] == 0
        for key in ("width", "height"):
            if key in node["inputs"]:
                assert node["inputs"][key] % 16 == 0


@pytest.mark.parametrize("quality", ["standard", "sound"])
def test_a_shot_that_starts_from_a_picture_is_valid(comfy, quality, tmp_path, monkeypatch):
    monkeypatch.setattr(folder_paths, "input_directory", str(tmp_path))
    (tmp_path / "start é.png").write_bytes(b"x")
    for workflow in (recipes.shot_workflow("a cat", quality, 1280, 720, 5, 7, "start é.png [input]"), recipes.build_workflow(make_plan(2), quality, "landscape", False, 7, picture="start é.png [input]")):
        valid, error, _, node_errors = validate(comfy[0], workflow)
        assert valid and not node_errors, (error, node_errors)
        kinds = {id: node["class_type"] for id, node in workflow.items()}
        assert [kinds[node["inputs"]["image"][0]] for node in workflow.values() if node["class_type"] == "ImageFromBatch" and node["inputs"]["length"] == 1] == ["LoadImage"]  # one picture of a GIF
        if quality == "sound":  # as in ComfyUI's own template
            resize, = [node["inputs"] for node in workflow.values() if node["class_type"] == "ResizeImageMaskNode"]
            assert resize["resize_type.longer_size"] == 1536 and [kinds[node["inputs"]["image"][0]] for node in workflow.values() if node["class_type"] == "LTXVPreprocess"] == ["ResizeImageMaskNode"]
        starts = [node for node in workflow.values() if node["class_type"] in ("Wan22ImageToVideoLatent", "LTXVImgToVideoInplace") and ("start_image" in node["inputs"] or "image" in node["inputs"])]
        assert len(starts) == (1 if quality == "standard" else 2) and [node["class_type"] for node in workflow.values()].count("LoadImage") == 1  # LTX makes a draft first and refines it


@pytest.mark.parametrize("quality", ["small", "best"])
def test_a_model_without_start_pictures_says_which_ones_can(quality):
    with pytest.raises(ValueError, match="Standard or With sound"):
        recipes.shot_workflow("a cat", quality, 1280, 720, 5, 7, "x.png")
    assert "LoadImage" not in str(recipes.shot_workflow("a cat", quality, 1280, 720, 5, 7))


def test_longest_video_is_valid(comfy):
    workflow = recipes.build_workflow(make_plan(27), "small", "landscape", True, 2 ** 48)
    assert validate(comfy[0], workflow)[0]


def test_broken_timeline_is_refused_before_anything_runs(comfy):
    workflow = recipes.build_workflow(make_plan(1), "small", "landscape", False, 1)
    node = next(node for node in workflow.values() if node["class_type"] == "VideoStudioTimeline")
    for bad in ("not json", "{}", '{"clips": [{"src": "$0", "out": -1}]}'):
        node["inputs"]["timeline"] = bad
        valid, _, _, errors = validate(comfy[0], workflow)
        assert not valid and "Timeline" in str(errors)


GRAPH = {
    "3": {"type": "KSampler", "inputs": {"steps": 20, "model": ["4", 0]}},
    "4": {"type": "CheckpointLoaderSimple", "inputs": {}},
    "8": {"type": "VAEDecode", "inputs": {}},
}


def test_good_node_edits_are_kept(comfy):
    ops = [
        {"op": "set", "id": 3, "input": "steps", "value": "30"}, {"op": "set", "id": "3", "input": "sampler_name", "value": "euler"},
        {"op": "add", "id": "new1", "type": "ImageScaleBy", "values": {"scale_by": 2}}, {"op": "connect", "from": "8", "output": 0, "to": "new1", "input": "image"},
        {"op": "add", "id": "new2", "type": "PreviewAny", "values": {}}, {"op": "connect", "from": "new1", "output": 0, "to": "new2", "input": "source"},
        {"op": "remove", "id": "4"}, {"op": "run"},
    ]
    kept, notes = comfy[1].check_ops(ops, GRAPH)
    assert notes == [] and len(kept) == len(ops) and kept[0]["value"] == 30
    assert "4" in GRAPH and GRAPH["3"]["inputs"]["steps"] == 20


@pytest.mark.parametrize("op", [
    {}, {"op": "explode"}, {"op": "add", "id": "a", "type": "NoSuchNode"}, {"op": "add", "id": "3", "type": "KSampler"}, {"op": "add", "id": "<img>", "type": "KSampler"}, {"op": "add", "type": ["KSampler"], "id": "b"},
    {"op": "set", "id": "99", "input": "steps", "value": 1}, {"op": "set", "id": "3", "input": "nope", "value": 1}, {"op": "set", "id": "3", "input": "steps", "value": 0}, {"op": "set", "id": "3", "input": "steps", "value": True},
    {"op": "set", "id": "3", "input": "cfg", "value": float("nan")}, {"op": "set", "id": "3", "input": "steps", "value": float("inf")}, {"op": "set", "id": "3", "input": "sampler_name", "value": "magic"}, {"op": "set", "id": "3", "input": "model", "value": "x"}, {"op": "set", "id": "3", "input": ["steps"], "value": 1},
    {"op": "connect", "from": "8", "output": 0, "to": "3", "input": "model"}, {"op": "connect", "from": "4", "output": 9, "to": "3", "input": "model"}, {"op": "connect", "from": "4", "output": -1, "to": "3", "input": "model"},
    {"op": "connect", "from": "4", "output": 0, "to": "3", "input": "nope"}, {"op": "remove", "id": None},
])
def test_bad_node_edits_are_dropped_with_a_reason(comfy, op):
    kept, notes = comfy[1].check_ops([op], GRAPH)
    assert kept == [] and len(notes) == 1


def test_edits_after_a_removed_node_are_dropped(comfy):
    kept, notes = comfy[1].check_ops([{"op": "remove", "id": "3"}, {"op": "set", "id": "3", "input": "steps", "value": 5}], GRAPH)
    assert [op["op"] for op in kept] == ["remove"] and len(notes) == 1


def test_flexible_inputs_can_be_used(comfy):
    ops = [
        # an input that takes an image or a mask passes the same kind on
        {"op": "add", "id": "blur", "type": "ImageBlur", "values": {}}, {"op": "connect", "from": "8", "output": 0, "to": "blur", "input": "image"},
        # sub-settings belong to the chosen option, in any order
        {"op": "add", "id": "size", "type": "ResizeImageMaskNode", "values": {"resize_type.multiplier": 2, "resize_type": "scale by multiplier"}}, {"op": "connect", "from": "blur", "output": 0, "to": "size", "input": "input"},
        # a growing list takes the next free place
        {"op": "add", "id": "batch", "type": "BatchImagesNode", "values": {}},
        {"op": "connect", "from": "size", "output": 0, "to": "batch", "input": "images"}, {"op": "connect", "from": "8", "output": 0, "to": "batch", "input": "images"},
        {"op": "remove", "id": "size"}, {"op": "connect", "from": "blur", "output": 0, "to": "batch", "input": "images"},
        {"op": "set", "id": "3", "input": "steps", "value": 9},
    ]
    kept, notes = comfy[1].check_ops(ops, GRAPH)
    assert notes == [] and len(kept) == len(ops)
    assert [op["input"] for op in kept if op.get("to") == "batch"] == ["images.image0", "images.image1", "images.image0"]


@pytest.mark.parametrize("op", [
    {"op": "connect", "from": "4", "output": 0, "to": "blur", "input": "image"},  # a model is not an image
    {"op": "set", "id": "size", "input": "resize_type", "value": "by magic"},
    {"op": "set", "id": "size", "input": "resize_type.multiplier", "value": 2},  # belongs to another option
    {"op": "set", "id": "size", "input": "resize_type.width", "value": -5},
    {"op": "connect", "from": "4", "output": 0, "to": "batch", "input": "images"},
])
def test_flexible_inputs_are_still_checked(comfy, op):
    graph = GRAPH | {"blur": {"type": "ImageBlur", "inputs": {}}, "size": {"type": "ResizeImageMaskNode", "inputs": {}}, "batch": {"type": "BatchImagesNode", "inputs": {}}}
    kept, notes = comfy[1].check_ops([op], graph)
    assert kept == [] and len(notes) == 1


def test_descriptions_name_the_settings_of_every_option(comfy):
    text = comfy[1].describe_type("ResizeImageMaskNode")
    assert "scale by multiplier" in text and "resize_type.multiplier" in text and "resize_type.width" in text and "IMAGE,MASK" in text
    assert "images.image0: IMAGE" in comfy[1].describe_type("BatchImagesNode")
    assert "COMFY_" not in "".join(comfy[1].describe_type(kind) for kind in nodes.NODE_CLASS_MAPPINGS)


def test_choices_are_plain_values(comfy):
    for kind in nodes.NODE_CLASS_MAPPINGS:
        for name, (_, options) in comfy[1].inputs_of(kind, None).items():
            assert not [choice for choice in options.get("options") or [] if isinstance(choice, Enum)], (kind, name)


def test_random_node_edits_never_crash(comfy):
    rng = random.Random(4)
    values = [None, 0, 3, "3", "4", "8", "new", "KSampler", "steps", "model", 1e400, [], {}, True, "image", -1]
    keys = ["id", "type", "values", "input", "value", "from", "output", "to"]
    for _ in range(1500):
        ops = [{"op": rng.choice(["add", "set", "connect", "remove", None])} | {key: rng.choice(values) for key in keys} for _ in range(3)]
        kept, notes = comfy[1].check_ops(ops, GRAPH)
        assert len(kept) + len(notes) == 3


def test_every_node_type_can_be_described(comfy):
    for kind in nodes.NODE_CLASS_MAPPINGS:
        assert comfy[1].describe_type(kind).startswith(kind)
    assert "ImageUpscaleWithModel" in comfy[1].find_types("please upscale the image with a model")


def test_the_assistant_workflow_is_valid(comfy, monkeypatch):
    loop, assistant = comfy
    seen = {}

    async def stop(prompt_id, prompt, targets):
        seen["result"] = await real(prompt_id, prompt, targets)
        return False, {}, [], {}
    real = execution.validate_prompt
    monkeypatch.setattr(assistant.execution, "validate_prompt", stop)
    monkeypatch.setattr(assistant.models, "installed", lambda folder, path, repo=None: True)
    with pytest.raises(assistant.AssistantError):
        loop.run_until_complete(assistant.ask("system", "question"))
    assert seen["result"][0], seen["result"]


def test_half_a_download_is_not_a_model(comfy, monkeypatch, tmp_path):
    import huggingface_hub
    target = tmp_path / "models"
    monkeypatch.setattr(folder_paths, "models_dir", str(target))
    monkeypatch.setattr(folder_paths, "get_folder_paths", lambda folder: [str(target / folder)])
    monkeypatch.setattr(models, "installed", lambda folder, path, repo=None: (target / folder / os.path.basename(path)).exists())
    asked = []

    def fetch(repo, path, local_dir):
        asked.append((repo, path))
        if len(asked) == 2:
            raise ConnectionError("gone")
        file = os.path.join(local_dir, os.path.basename(path))
        os.makedirs(local_dir, exist_ok=True)
        with open(file, "w") as out:
            out.write("x")
        return file
    monkeypatch.setattr(huggingface_hub, "hf_hub_download", fetch)
    with pytest.raises(ConnectionError):
        models.download("small")
    assert [file["installed"] for file in models.status("small")] == [True, False, False, False, False]
    assert models.download("small") == 4
    assert all(file["installed"] for file in models.status("small"))
    assert models.download("small") == 0
