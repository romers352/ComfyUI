"""The Colab notebook and its helper, without Colab."""
import inspect
import json
import os
from types import SimpleNamespace

import pytest

from video_studio import models, notebook_client as client, recipes

NOTEBOOK = os.path.join(os.path.dirname(os.path.dirname(__file__)), "Video_Studio_Colab.ipynb")


def test_notebook_cells_are_valid_python():
    with open(NOTEBOOK, encoding="utf-8") as file:
        cells = ["".join(cell["source"]) for cell in json.load(file)["cells"] if cell["cell_type"] == "code"]
    assert len(cells) == 4
    for cell in cells:
        compile(cell, "cell", "exec")
    offered = json.loads(cells[0].split("quality = ")[1].split("#@param ")[1].splitlines()[0])
    assert offered == list(recipes.QUALITIES) and f'quality = "{recipes.DEFAULT}"' in cells[0]
    assert list(inspect.signature(client.make_video).parameters) == ["request", "quality", "shape", "seconds", "music", "voice", "subtitles", "beat"]
    assert [cell.split(" {")[0] for cell in cells] == ["#@title 1. Set up", "#@title 2. Open ComfyUI", "#@title 3. Make a video", "#@title 4. Change the video"]
    voices = json.loads(cells[2].split("voice = ")[1].split("#@param ")[1].splitlines()[0])
    assert voices == ["no voice", *models.PEOPLE]


def test_video_is_followed_until_it_is_done(monkeypatch, tmp_path):
    answers = {
        "api/video_studio/create": [{"job": "a"}],
        "api/video_studio/job/a": [{"job": "a"}, {"plan": {"title": "T", "shots": [{"prompt": "p"}]}, "notes": [], "workflow": {"1": {}}}],
        "api/prompt": [{"prompt_id": "b"}],
        "api/jobs/b": [{"status": "pending"}, {"status": "in_progress"}, {"status": "completed", "outputs": {"1": {"images": []}, "2": {"images": [{"filename": "v.mp4", "subfolder": "s"}], "video_studio": ['{"clips": []}']}}}],
    }
    monkeypatch.setattr(client, "call", lambda path, body=None: answers[path].pop(0))
    monkeypatch.setattr(client.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(client, "output_folder", str(tmp_path))
    assert client.make_video("a cat") == (os.path.join(str(tmp_path), "s", "v.mp4"), {"clips": []})


@pytest.mark.parametrize("job, words", [
    ({"status": "failed", "execution_error": {"exception_message": "out of memory"}}, "out of memory"), ({"status": "cancelled"}, "cancelled"),
])
def test_a_failed_video_says_why(monkeypatch, job, words):
    monkeypatch.setattr(client, "call", lambda path, body=None: {"prompt_id": "b"} if path == "api/prompt" else job)
    with pytest.raises(client.VideoStudioError, match=words):
        client.run({})


def test_a_stopped_comfyui_is_explained(monkeypatch):
    monkeypatch.setattr(client, "PORT", 1)  # nothing listens there
    monkeypatch.setattr(client, "server", SimpleNamespace(poll=lambda: -9))
    with pytest.raises(client.VideoStudioError, match="smaller model"):
        client.call("video_studio/config")
