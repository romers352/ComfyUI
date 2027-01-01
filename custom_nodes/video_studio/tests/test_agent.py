"""The agent: what it reads, which of the model's ideas are kept, and how a question is stopped. Every built-in node is loaded, no model."""
import asyncio
import json
import random
import time
from pathlib import Path

import pytest
from PIL import Image

import folder_paths
import nodes
from test_api import JUNK, api, refused  # noqa: F401  the fixture and helpers of the other routes
from test_workflow import comfy  # noqa: F401

GRAPH = {
    "3": {"type": "KSampler", "title": "KSampler", "inputs": {"steps": 20, "cfg": 7.0, "sampler_name": "euler", "model": ["4", 0]}},
    "4": {"type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "gone.safetensors"}},
    "9": {"type": "Subgraph", "title": "Image to Video", "inputs": {"prompt": "a dragon", "width": 640}, "spec": {
        "inputs": {"prompt": {"type": "STRING"}, "width": {"type": "INT", "min": 16, "max": 4096}, "model": {"type": "COMBO", "options": ["a.safetensors"]}, "start_image": {"type": "IMAGE"}}, "outputs": ["VIDEO"]}},
    "12": {"type": "LoadImage", "inputs": {"image": "example.png"}},
}


@pytest.fixture
def agent(comfy, monkeypatch):  # noqa: F811
    """agent(reply, **more) is the answer to a request when the model says `reply`; agent.asked is what the model was asked."""
    loop, assistant = comfy

    def answer(reply, request="do it", graph=GRAPH, **more):
        async def ask(system, question, max_length=2048, **more):
            answer.asked, answer.more = question, more
            return reply if isinstance(reply, str) else json.dumps(reply)
        monkeypatch.setattr(assistant, "ask", ask)
        return loop.run_until_complete(assistant.chat(request, graph, **more))
    answer.assistant = assistant
    return answer


def test_settings_of_a_subgraph_can_be_changed_and_are_checked(agent):
    found = agent({"reply": "ok", "ops": [
        {"op": "set", "id": "9", "input": "prompt", "value": "a boat"}, {"op": "set", "id": 9, "input": "width", "value": 1280},
        {"op": "connect", "from": "12", "output": 0, "to": "9", "input": "start_image"},
        {"op": "set", "id": "9", "input": "width", "value": 99999}, {"op": "set", "id": "9", "input": "model", "value": "b.safetensors"}, {"op": "set", "id": "9", "input": "height", "value": 5},
        {"op": "connect", "from": "9", "output": 0, "to": "3", "input": "model"}, {"op": "connect", "from": "9", "output": 1, "to": "3", "input": "model"}, {"op": "add", "id": "n", "type": "Subgraph"}]})
    assert [op["op"] for op in found["ops"]] == ["set", "set", "connect"] and len(found["notes"]) == 6
    assert "Node 9 (prompt: STRING; width: INT; model: one of a.safetensors; start_image: IMAGE) -> 0 VIDEO" in agent.asked


def test_a_node_can_be_bypassed(agent):
    ops = [{"op": "bypass", "id": "3"}, {"op": "bypass", "id": "3", "on": False}, {"op": "bypass", "id": "3", "on": "yes"}, {"op": "bypass", "id": "77"}]
    found = agent({"ops": ops})
    assert found["ops"] == [{"op": "bypass", "id": "3", "on": True}, {"op": "bypass", "id": "3", "on": False}] and len(found["notes"]) == 2


def test_a_ready_made_workflow_is_opened_alone(agent):
    name = agent.assistant.find_templates("image to video")[0]["name"]
    found = agent({"reply": "Opened.", "ops": [{"op": "set", "id": "3", "input": "steps", "value": 5}, {"op": "open_template", "name": name}, {"op": "open_template", "name": name}]})
    assert [op["op"] for op in found["ops"]] == ["open_template"] and found["ops"][0]["name"] == name and found["ops"][0]["title"]
    # what became of its other edits is no news: they were meant for the workflow that is opened
    found = agent({"reply": "Opened.", "ops": [{"op": "set", "id": "77", "input": "steps", "value": 5}, {"op": "open_template", "name": name}, {"op": "remove", "id": "gone"}]})
    assert [op["op"] for op in found["ops"]] == ["open_template"] and found["notes"] == []
    found = agent({"reply": "A film.", "ops": [{"op": "set", "id": "77", "input": "steps", "value": 5}, {"op": "make_video", "request": "a boat"}]})
    assert [op["op"] for op in found["ops"]] == ["make_video"] and found["notes"] == []
    for wrong in ("../../secret", "api_kling45_preview_i2v", "index", None, ["x"], ""):  # not there, or needs a paid service
        assert agent({"ops": [{"op": "open_template", "name": wrong}]})["ops"] == []
    again = agent({"ops": [{"op": "open_template", "name": name}, {"op": "make_video", "request": "x"}, {"op": "set", "id": "9", "input": "prompt", "value": "a boat"}]}, opened=name)
    assert [op["op"] for op in again["ops"]] == ["set"] and "You have just opened" in agent.asked and "for open_template" not in agent.asked


def test_every_ready_made_workflow_needs_open_models_only_and_is_there(agent):
    known = agent.assistant.templates()
    assert len(known) > 100 and all(entry["openSource"] is True and not name.startswith("api_") for name, entry in known.items())


@pytest.mark.parametrize("request_text, wanted", [
    ("Build an image-to-video workflow", "image to video"), ("animate my photo", "image to video"), ("text to image please", "text to image"), ("make some music", "music"), ("upscale my video", "video upscale")])
def test_the_first_ready_made_workflows_fit_the_request(agent, request_text, wanted):
    assert all(wanted in entry["title"].lower() for entry in agent.assistant.find_templates(request_text)[:3])


def test_a_request_in_another_language_still_gets_workflows(agent):
    assert len(agent.assistant.find_templates("मेरो फोटोबाट भिडियो बनाऊ")) == 8


def test_a_video_idea_is_checked(agent):
    found = agent({"ops": [{"op": "make_video", "request": " A  robot ", "seconds": 7.6}, {"op": "set", "id": "3", "input": "steps", "value": 5}]})
    assert found["ops"] == [{"op": "make_video", "request": "A robot", "seconds": 8}]
    for wrong in ({}, {"request": ""}, {"request": 5}, {"request": "x", "seconds": 1e9}, {"request": "x", "seconds": "ten"}, {"request": "x", "seconds": True}):
        assert agent({"ops": [{"op": "make_video"} | wrong]})["ops"] == []


@pytest.mark.parametrize("reply, shown", [
    ("KSampler removes noise.\n\n- step by step", "KSampler removes noise.\n\n- step by step"),
    ('{"reply": "Line one\n- two   words", "ops": []}', "Line one\n- two words"),
    ('{"reply": "I ran it.", "ops": [{"op": "set", "id": "77", "input": "steps", "value": 1}]}', "I could not make this change."),
    ('{"reply": "", "ops": [{"op": "free_memory"}]}', "Done."),
    ("", "I could not turn that into a change. Try naming the node."), ("{", "I could not turn that into a change. Try naming the node."), ('{"reply": 5, "ops": null}', "I could not turn that into a change. Try naming the node.")])
def test_the_words_the_user_sees(agent, reply, shown):
    assert agent(reply)["reply"] == shown


def test_the_model_reads_what_the_user_means(agent):
    agent("ok", "why?", history=[{"role": "user", "text": "hello"}, {"role": "agent", "text": "hi"}], selected=["3", "gone"], problem="node 3: out of memory", files=["cat.png"])
    for words in ('3 "KSampler" (selected): KSampler', "About the selected nodes:\nKSampler: ", "The last run failed: node 3: out of memory", "node 4: gone.safetensors is not available for ckpt_name", "node 3: nothing is connected to positive",
                  "already in the input folder: cat.png", "Earlier in this chat:\nUser: hello\nYou: hi", "Request: why?"):
        assert words in agent.asked
    agent("ok", graph={})
    assert "Problems" not in agent.asked and "Earlier in this chat" not in agent.asked and "inputs, a link is [id, output]):\nempty\n" in agent.asked


def test_junk_from_the_model_or_the_page_never_breaks_the_agent(agent):
    pick = random.Random(3).choice
    names = [*agent.assistant.templates()][:3]
    values = [*JUNK, "3", "9", "12", "prompt", "steps", "model", 0, *names]
    for _ in range(400):
        ops = [{"op": pick(["add", "set", "connect", "remove", "bypass", "open_template", "make_video", "run", None, 5])} | {key: pick(values) for key in ("id", "type", "values", "input", "value", "from", "output", "to", "on", "name", "request", "seconds")} for _ in range(3)]
        kept, notes = agent.assistant.check_ops(ops, agent.assistant.clean_graph(GRAPH))
        assert len(kept) + len(notes) == 3
    for _ in range(400):
        node = {key: pick([*JUNK, "KSampler", "Subgraph", {"inputs": {"a": pick(JUNK)}, "outputs": pick(JUNK)}, {"inputs": {"a": {"type": pick(JUNK), "options": pick(JUNK), "min": pick(JUNK)}}, "outputs": [pick(JUNK)]}]) for key in ("type", "title", "inputs", "spec", "bypassed") if pick([0, 1, 1])}
        try:
            agent("ok", graph={"1": node, "3": GRAPH["3"]}, selected=["1"])
        except ValueError:
            pass  # a readable message for the user


@pytest.mark.parametrize("wrong", [
    {"request": ""}, {"request": 5}, {"request": "x" * 8001}, {"graph": []}, {"graph": None}, {"history": "x"}, {"history": [5]}, {"history": [{"role": "system", "text": "x"}]}, {"history": [{"text": "x"}]}, {"history": [{"role": "user", "text": "x"}] * 101},
    {"files": [5]}, {"files": ["a"] * 21}, {"files": {}}, {"selected": [5]}, {"selected": "3"}, {"opened": "nothing"}, {"opened": 5}, {"opened": ["x"]}])
def test_a_wrong_question_gets_a_readable_refusal(api, wrong):  # noqa: F811
    assert refused(api("POST", "chat", {"request": "hi", "graph": {}} | wrong))


def test_a_question_goes_through_the_server(api, monkeypatch):  # noqa: F811
    from video_studio import assistant

    async def ask(system, question, max_length=2048, **more):
        assert question.count("\nUser: ") == 8 and "x" * 800 in question and "x" * 801 not in question
        return "Hello **you**"
    monkeypatch.setattr(assistant, "ask", ask)
    assert api("POST", "chat", {"request": "hi", "graph": {}, "history": [{"role": "user", "text": "x" * 5000}] * 20, "problem": 5}).data == {"ops": [], "reply": "Hello **you**", "notes": [], "unread": []}


@pytest.mark.parametrize("key", [None, 5, [], {}, "download"])
def test_stop_needs_the_id_of_a_job(api, key):  # noqa: F811
    assert refused(api("POST", "stop", {"job": key}))
    assert api("POST", "stop", {"job": "unknown"}).data == {"stopped": False}


@pytest.mark.parametrize("running", [False, True])
def test_a_stopped_question_leaves_the_queue(comfy, monkeypatch, running):  # noqa: F811
    """A waiting question is taken out, a running one is interrupted, and so is one that takes too long."""
    from server import PromptServer
    loop, assistant = comfy
    did = []

    class Queue:
        def put(self, item):
            self.id = item[1]

        def get_current_queue_volatile(self):
            return ([(0, self.id)], []) if running else ([], [(0, self.id)])

        def get_history(self, prompt_id):
            return {}

        def delete_queue_item(self, wanted):
            did.append(("delete", wanted((0, self.id))))
            return not running

        def interrupt_if_running(self, prompt_id):
            did.append(("interrupt", prompt_id == self.id))

    async def valid(*args):
        return True, None, [], {}
    monkeypatch.setattr(PromptServer.instance, "prompt_queue", Queue(), raising=False)
    monkeypatch.setattr(assistant.execution, "validate_prompt", valid)
    monkeypatch.setattr(assistant.models, "installed", lambda *args: True)

    async def stopped():
        task = asyncio.create_task(assistant.ask("a", "b"))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    loop.run_until_complete(stopped())
    wanted = [("delete", True), *([("interrupt", True)] if running else [])]
    assert did == wanted
    did.clear()
    monkeypatch.setattr(assistant, "TIMEOUT", 0)
    started = time.monotonic()
    with pytest.raises(assistant.AssistantError, match="too long"):
        loop.run_until_complete(assistant.ask("a", "b"))
    assert did == wanted and time.monotonic() - started < 5


def test_either_size_of_the_model_will_do(monkeypatch):
    from video_studio import models
    monkeypatch.setattr(models, "installed", lambda folder, path, repo=None: path == models.BRAIN_LARGE[2])
    assert [file["installed"] for file in models.status("assistant")] == [True]
    monkeypatch.setattr(models, "installed", lambda folder, path, repo=None: False)
    assert [file["name"] for file in models.status("assistant")] == ["gemma4_e2b_it_int8_convrot.safetensors"]
    assert models.BRAIN_SMALL in models.missing("fast") and models.BRAIN_LARGE in models.missing("standard")
    monkeypatch.setattr(models, "installed", lambda folder, path, repo=None: path == models.BRAIN_LARGE[2])
    assert not {models.BRAIN_SMALL, models.BRAIN_LARGE} & {*models.missing("fast"), *models.missing("standard")}, "nobody needs both"


def test_every_listed_node_keeps_its_description_short(agent):
    agent("ok", "image", graph={str(i): {"type": kind, "inputs": {}} for i, kind in enumerate(list(nodes.NODE_CLASS_MAPPINGS)[:200])}, selected=[str(i) for i in range(200)])
    assert len(agent.asked) < 150_000  # a long workflow still makes one question of a sensible size


# ---------- faults that testers found ----------

NO_CHANGE = "I could not turn that into a change. Try naming the node."


@pytest.mark.parametrize("reply, shown", [
    ('{"reply": "It makes one picture."}', "It makes one picture."), ('{"reply": "It makes one picture.", "ops": null}', "It makes one picture."), ('```json\n{"reply": "It makes one picture.", "ops": {}}\n```', "It makes one picture."),
    ('{"reply": "It makes \\"one\\" picture.\\nIt us', 'It makes "one" picture.\nIt us'), ('{"reply": "It is caf\\u00', "It is caf"),  # cut off
    ("Write {red|blue} cat in the prompt.", "Write {red|blue} cat in the prompt."), ('Put {"a": 1} in the field.', 'Put {"a": 1} in the field.'), ('{"ops": []}', NO_CHANGE)])
def test_a_good_answer_in_the_wrong_form_is_shown(agent, reply, shown):
    assert agent(reply, "Explain this workflow") == {"ops": [], "reply": shown, "notes": [], "unread": []}


def test_one_edit_that_is_not_in_a_list_is_still_made(agent):
    assert agent({"reply": "ok", "ops": {"op": "set", "id": "3", "input": "steps", "value": 30}})["ops"] == [{"op": "set", "id": "3", "input": "steps", "value": 30}]


def test_the_model_cannot_stop_a_run(agent):
    found = agent({"reply": "I stopped it.", "ops": [{"op": "stop"}]})  # its answer always comes after the run that was meant
    assert found["ops"] == [] and found["reply"] == "I could not make this change." and '"stop"' not in agent.assistant.CHAT_SYSTEM


def test_nodes_of_paid_services_are_neither_offered_nor_added(agent, monkeypatch):
    monkeypatch.setitem(nodes.NODE_CLASS_MAPPINGS, "MegaCloudVideo", type("MegaCloudVideo", (nodes.LoadImage,), {"API_NODE": True}))
    found = agent({"ops": [{"op": "add", "id": "n", "type": "MegaCloudVideo"}]}, "add the mega cloud video node", graph={})
    assert "MegaCloudVideo" not in agent.asked
    assert found["ops"] == [] and "paid" in found["notes"][0]


def test_a_setting_that_another_node_gives_is_not_changed(agent):
    graph = GRAPH | {"5": {"type": "KSampler", "inputs": {"steps": ["9", 0], "cfg": 1.0}}, "6": {"type": "KSampler", "inputs": {"steps": ["-10", 1]}}}
    found = agent({"reply": "The steps are 30.", "ops": [{"op": "set", "id": "5", "input": "steps", "value": 30}, {"op": "set", "id": "6", "input": "steps", "value": 30}]}, graph=graph)
    assert found["ops"] == [] and found["reply"] == "I could not make this change."
    assert found["notes"] == ["Skipped set: steps gets its value from node 9 (Image to Video).", "Skipped set: steps gets its value from outside this subgraph."]


def test_a_value_that_is_there_already_is_told(agent):
    found = agent({"reply": "The steps are 20 now.", "ops": [{"op": "set", "id": "3", "input": "steps", "value": 20}, {"op": "set", "id": "3", "input": "cfg", "value": 7}]})
    assert found["ops"] == [] and found["notes"] == ["Skipped set: steps is already 20.", "Skipped set: cfg is already 7.0."]


def test_the_file_a_loader_shows_by_itself_can_be_chosen(agent, tmp_path, monkeypatch):
    """A new loader shows some file; only the edit tells the page that the user wants this one."""
    monkeypatch.setattr("folder_paths.get_input_directory", lambda: str(tmp_path))
    (tmp_path / "a.png").write_bytes(b"x")
    edit = {"op": "set", "id": "1", "input": "image", "value": "a.png"}
    found = agent({"ops": [edit]}, graph={"1": {"type": "LoadImage", "title": "Load Image", "inputs": {"image": "a.png"}}})
    assert found["ops"] == [edit] and found["notes"] == []


def test_a_socket_takes_no_value(agent):
    kind, name = next((kind, name) for kind in nodes.NODE_CLASS_MAPPINGS for name, (io_type, options) in agent.assistant.inputs_of(kind, None).items() if io_type in ("STRING", "INT", "FLOAT") and options.get("forceInput"))
    found = agent({"ops": [{"op": "add", "id": "n", "type": kind, "values": {name: 5}}]})
    assert found["ops"] == [{"op": "add", "id": "n", "type": kind, "values": {}}] and found["notes"] == [f"Skipped {name} of the new {kind}: {name} needs a connection."]


def test_a_new_node_stays_when_one_of_its_values_is_wrong(agent):
    found = agent({"ops": [{"op": "add", "id": "n", "type": "KSampler", "values": {"steps": 30, "cfg": "warm", "nothing": 1}}]})
    assert found["ops"] == [{"op": "add", "id": "n", "type": "KSampler", "values": {"steps": 30}}]
    assert found["notes"] == ["Skipped cfg of the new KSampler: cfg needs a number.", "Skipped nothing of the new KSampler: KSampler has no input nothing."]


def test_the_seed_can_be_kept(agent):
    graph = {"3": {"type": "KSampler", "inputs": {"seed": 5, "control_after_generate": "randomize"}}}
    assert agent({"ops": [{"op": "set", "id": "3", "input": "control_after_generate", "value": "fixed"}]}, graph=graph)["ops"] == [{"op": "set", "id": "3", "input": "control_after_generate", "value": "fixed"}]
    assert agent({"ops": [{"op": "set", "id": "3", "input": "control_after_generate", "value": "sometimes"}]}, graph=graph)["ops"] == []


@pytest.mark.parametrize("value, fine", [("pasted/image.png", True), ("clipspace/mask-1.png [input]", True), ("a.png [output]", True), ("gone.png", False), ("../secret.png", False), ("a.png", False)])
def test_pictures_that_comfyui_finds_are_no_problem(agent, tmp_path, monkeypatch, value, fine):
    for folder in ("input", "output"):
        monkeypatch.setattr(folder_paths, f"{folder}_directory", str(tmp_path / folder))
    for name in ("input/pasted/image.png", "input/clipspace/mask-1.png", "output/a.png", "secret.png"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(b"x")
    agent("ok", "why?", graph={"12": {"type": "LoadImage", "inputs": {"image": value}}})
    assert ("is not available for image" in agent.asked) is not fine


@pytest.mark.parametrize("setting", [["5", 0], {"a": 1}, None])
def test_a_choice_that_is_no_choice_breaks_nothing(agent, setting):
    graph = {"1": {"type": "ResizeImageMaskNode", "inputs": {"resize_type": setting}}}
    assert agent("fine", "explain it", graph=graph)["reply"] == "fine"


def test_a_file_keeps_its_name(comfy, api, tmp_path, monkeypatch):  # noqa: F811
    from video_studio import assistant
    name = "Screenshot  2026-01-01 at 3.45.12\u202fPM.png"  # macOS writes this space before PM
    (tmp_path / "input" / name).write_bytes(b"x")

    async def ask(system, question, max_length=2048, **more):
        told = question.split("already in the input folder: ")[1].split(". The loader nodes")[0]
        return json.dumps({"reply": "ok", "ops": [{"op": "set", "id": "12", "input": "image", "value": told}]})
    monkeypatch.setattr(assistant, "ask", ask)
    assert api("POST", "chat", {"request": "use it", "files": [name], "graph": {"12": {"type": "LoadImage", "inputs": {"image": "x.png"}}}}).data["ops"][0]["value"] == name


def test_a_fault_in_our_own_code_is_a_readable_message(api, monkeypatch):  # noqa: F811
    from video_studio import assistant

    async def ask(*_, **more):
        raise KeyError("foo")
    monkeypatch.setattr(assistant, "ask", ask)
    reply = api("POST", "chat", {"request": "x", "graph": {}})
    assert refused(reply) and "See the ComfyUI log" in reply.data["error"]


def test_a_stopped_question_leaves_the_history(comfy, monkeypatch):  # noqa: F811
    from server import PromptServer
    loop, assistant = comfy
    history = {}

    class Queue:
        def put(self, item):
            self.id = item[1]
            if quick:
                history[self.id] = {"outputs": {"3": {"text": ["hi"]}}}

        def get_current_queue_volatile(self):
            return ([(0, self.id)], [])

        def get_history(self, prompt_id):
            return {prompt_id: history[prompt_id]} if prompt_id in history else {}

        def delete_history_item(self, prompt_id):
            history.pop(prompt_id, None)

        def delete_queue_item(self, wanted):
            return False

        def interrupt_if_running(self, prompt_id):
            loop.call_later(0.1, history.__setitem__, prompt_id, {"outputs": {}})  # ComfyUI notes the end a little later

    async def valid(*args):
        return True, None, [], {}
    monkeypatch.setattr(PromptServer.instance, "prompt_queue", Queue(), raising=False)
    monkeypatch.setattr(assistant.execution, "validate_prompt", valid)
    monkeypatch.setattr(assistant.models, "installed", lambda *args: True)

    async def stopped():
        task = asyncio.create_task(assistant.ask("a", "b"))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.sleep(0.2)
    quick = False
    loop.run_until_complete(stopped())
    assert len(history) == 1
    quick = True
    assert loop.run_until_complete(assistant.ask("a", "b")) == "hi" and history == {}


THREE = json.dumps({"reply": "I have put your text into the prompt and set the steps to 30.", "ops": [
    {"op": "set", "id": "9", "input": "prompt", "value": "a boat"}, {"op": "set", "id": "3", "input": "steps", "value": 30}, {"op": "set", "id": "3", "input": "cfg", "value": 5}]})


def test_edits_that_were_lost_are_told(agent):
    """Cut anywhere after the words, the answer never claims edits that nobody made."""
    assert len(agent(THREE)["ops"]) == 3 and agent(THREE)["notes"] == []
    for end in range(THREE.index('", "ops"') + 1, len(THREE)):
        found = agent(THREE[:end])
        assert "missing" in found["notes"][-1] and (found["ops"] or found["reply"] == "I could not make this change."), THREE[:end]


@pytest.mark.parametrize("damaged", [
    THREE.replace('"steps", "value"', '"steps" "value"'), THREE.replace("30}", "True}"), THREE.replace(": [", ': "[').replace("]}", ']"}'), f'{{"response": {THREE}}}', THREE.replace("5}", "5 /* less */}"),
    '{"reply": "Done.", "ops": {"1": {"op": "set", "id": "3", "input": "steps", "value": 30}}}'])
def test_a_damaged_answer_is_told(agent, damaged):
    found = agent(damaged)
    assert "missing" in found["notes"][-1] and (found["ops"] or found["reply"] == "I could not make this change.")


def test_edits_for_a_refused_new_node_never_change_the_users_node(agent):
    edits = [{"op": "set", "id": "3", "input": "steps", "value": 5}, {"op": "connect", "from": "4", "output": 0, "to": "3", "input": "model"}, {"op": "remove", "id": "3"}]
    for new in ({"op": "add", "id": "3", "type": "KSampler"}, {"op": "add", "id": 3, "type": "NoSuchNode"}):
        found = agent({"reply": "I added a second sampler.", "ops": [new, *edits]})
        assert found["ops"] == [] and found["reply"] == "I could not make this change." and len(found["notes"]) == 4


def test_a_question_taken_out_of_the_queue_ends(comfy, monkeypatch):  # noqa: F811
    """With ComfyUI's real queue: somebody clears it while the question waits, or clears the history right after the answer."""
    from server import PromptServer
    loop, assistant = comfy

    async def valid(*args):
        return True, None, ["3"], {}
    monkeypatch.setattr(PromptServer.instance, "queue_updated", lambda: None, raising=False)
    queue = assistant.execution.PromptQueue(PromptServer.instance)
    monkeypatch.setattr(PromptServer.instance, "prompt_queue", queue, raising=False)
    monkeypatch.setattr(assistant.execution, "validate_prompt", valid)
    monkeypatch.setattr(assistant.models, "installed", lambda *args: True)

    async def ask(act):
        loop.call_later(0.5, act)
        return await asyncio.wait_for(assistant.ask("a", "b"), 5)

    def answer():
        queue.task_done(queue.get()[1], {"outputs": {"3": {"text": ["hi"]}}}, None)
    assert loop.run_until_complete(ask(answer)) == "hi"
    for act in (queue.wipe_queue, lambda: (answer(), queue.wipe_history())):
        with pytest.raises(assistant.AssistantError, match="taken out"):
            loop.run_until_complete(ask(act))


def test_helpers_of_paid_services_are_neither_offered_nor_added(agent, monkeypatch):
    monkeypatch.setitem(nodes.NODE_CLASS_MAPPINGS, "MegaCloudVoice", type("MegaCloudVoice", (nodes.LoadImage,), {"CATEGORY": "partner/audio/MegaCloud"}))
    found = agent({"ops": [{"op": "add", "id": "n", "type": "MegaCloudVoice"}]}, "add the mega cloud voice node", graph={})
    assert "MegaCloudVoice" not in agent.asked and found["ops"] == [] and "paid" in found["notes"][0]


@pytest.mark.parametrize("kind, name, value, wanted", [
    ("RandomCropImages", "control_after_generate", "fixed", "fixed"), ("VAEDecodeTripoSplat", "control_after_generate", "fixed", "fixed"),
    ("LTXVEmptyLatentAudio", "frame_rate", 24, 24), ("ColorToRGBInt", "color", "#Ff0000", "#Ff0000"), ("KSampler", "steps", 12.0, 12), ("KSampler", "seed", 2 ** 53 - 1, 2 ** 53 - 1)])
def test_settings_that_the_page_shows_can_be_changed(agent, kind, name, value, wanted):
    found = agent({"ops": [{"op": "set", "id": "1", "input": name, "value": value}]}, graph={"1": {"type": kind, "inputs": {}}})
    assert [op["value"] for op in found["ops"]] == [wanted], found["notes"]


@pytest.mark.parametrize("kind, name, value, why", [
    ("KSampler", "steps", 12.9, "whole number"), ("KSampler", "seed", 12345678901234567891, "9007199254740991"), ("KSampler", "steps", "many", "number"), ("KSampler", "cfg", float("nan"), "between"), ("KSampler", "steps", float("inf"), "number"),
    ("ColorToRGBInt", "color", "red", "#ff0000"), ("ColorToRGBInt", "color", 5, "#ff0000"), ("ColorToRGBInt", "color", "#ff0000; x", "#ff0000")])
def test_a_value_that_would_become_another_one_is_refused(agent, kind, name, value, why):
    found = agent({"reply": "Done.", "ops": [{"op": "set", "id": "1", "input": name, "value": value}]}, graph={"1": {"type": kind, "inputs": {}}})
    assert found["ops"] == [] and why in found["notes"][0]


@pytest.mark.parametrize("words", ["make a 3d object from my picture", "turn text into 3d", "Build a 3D object from this photo"])
def test_a_wish_for_3d_gets_3d_workflows(agent, words):
    assert any("3d" in f"{entry['title']} {entry.get('tags')} {entry['group']}".lower() for entry in agent.assistant.find_templates(words)[:3])


@pytest.mark.parametrize("words, kind", [("Add a node that saves my pictures", "SaveImage"), ("join two videos", "ConcatenateVideo"), ("make the pictures sharper", "ImageSharpen"), ("make the picture bigger", "ImageUpscaleWithModel"), ("add a clip text encode", "CLIPTextEncode")])
def test_everyday_words_find_the_node(agent, words, kind):
    assert kind in agent.assistant.find_types(words)


def test_a_node_of_an_add_on_that_is_not_installed_can_be_removed(agent):
    graph = GRAPH | {"99": {"type": "FancyBlur", "title": "Fancy Blur", "missing": True, "inputs": {"image": ["12", 0]}, "spec": {"inputs": {"image": {"type": "IMAGE"}}, "outputs": ["IMAGE"]}}}
    assert agent({"ops": [{"op": "remove", "id": "99"}]}, "why does it fail?", graph=graph)["ops"] == [{"op": "remove", "id": "99"}]
    assert "node 99: FancyBlur is not installed" in agent.asked


@pytest.mark.parametrize("answer, shown", [
    ('{"reply": "It removes noise.", "ops": []', "It removes noise."), ('{"reply": "It removes noise.", "ops": [],}', "It removes noise."), ('{"reply": "It removes noise.", "ops": [ ... ]}', "It removes noise."),
    ('{"reply": "Turn up the "cfg" setting.", "ops": []}', 'Turn up the "cfg" setting.'), ('{"reply": "Turn up the "cfg" setting."}', 'Turn up the "cfg" setting.'), ('```json\n{"response": {"reply": "Say "hi".\nThen run it.", "ops": []}}\n```', 'Say "hi".\nThen run it.'),
    (r'{"reply": "It is in C:\ComfyUI\models, \"now\".", "ops": []}', r'It is in C:\ComfyUI\models, "now".')])
def test_an_explanation_with_a_slip_in_its_form_is_shown(agent, answer, shown):
    assert agent(answer, "What does it do?") == {"ops": [], "reply": shown, "notes": [], "unread": []}


def test_a_muted_node_can_be_bypassed_or_switched_on(agent):
    graph = {"3": GRAPH["3"] | {"muted": True}}
    for on in (True, False):
        found = agent({"ops": [{"op": "bypass", "id": "3", "on": on}, {"op": "bypass", "id": "3", "on": on}]}, graph=graph)
        assert found["ops"] == [{"op": "bypass", "id": "3", "on": on}] and "already" in found["notes"][0]
    assert '3 "KSampler" (muted): KSampler' in agent.asked


@pytest.mark.parametrize("state", ["bypassed", "muted"])
def test_a_node_that_is_switched_off_is_no_problem(agent, state):
    graph = {"99": {"type": "FancyBlur", "missing": True, "inputs": {}, "spec": {"inputs": {}, "outputs": ["IMAGE"]}}, "4": GRAPH["4"], "3": GRAPH["3"]}
    agent("ok", "why?", graph=graph)
    assert "node 99: " in agent.asked and "node 4: " in agent.asked and "node 3: " in agent.asked
    agent("ok", "why?", graph={key: node | {state: True} for key, node in graph.items()})
    assert "Problems in this workflow" not in agent.asked


# ---------- pictures, and the choice of the model ----------

def picture(path, size=(640, 480), color=(200, 30, 30), **more):
    Image.new("RGB", size, color).save(path, **more)


def test_the_model_sees_the_attached_pictures_in_their_order(api, tmp_path, monkeypatch):  # noqa: F811
    """Upright, small, and only the first moment of a moving picture. What nobody can read is told and stops nothing."""
    from video_studio import assistant
    seen = []

    async def ask(system, question, max_length=2048, pictures=(), brain="auto"):
        seen.append((question, brain, [folder_paths.get_annotated_filepath(name) for name in pictures]))
        return "I see them"
    monkeypatch.setattr(assistant, "ask", ask)
    exif = Image.Exif()
    exif[0x0112] = 6  # a phone held upright stores the picture on its side
    picture(tmp_path / "input/on its side.jpg", (3000, 1500), exif=exif)
    frames = [Image.new("RGB", (64, 64), color) for color in ("lime", "red", "red")]
    frames[0].save(tmp_path / "input/moving.gif", save_all=True, append_images=frames[1:])
    Image.new("RGBA", (50, 50), (0, 0, 255, 128)).save(tmp_path / "input/glass.png")
    (tmp_path / "input/broken.png").write_bytes(b"no picture")
    (tmp_path / "secret.png").write_bytes(b"x")
    found = api("POST", "chat", {"request": "what is it?", "graph": {}, "pictures": ["on its side.jpg", "broken.png", "moving.gif", "glass.png"], "brain": "small"}).data
    question, brain, paths = seen.pop()
    assert found["reply"] == "I see them" and brain == "small" and len(paths) == 3
    assert "3 pictures" in question and question.index("on its side.jpg") < question.index("moving.gif") < question.index("glass.png") and "broken.png" not in question
    assert len(found["notes"]) == 1 and "broken.png" in found["notes"][0] and found["unread"] == ["broken.png"]
    with Image.open(paths[0]) as upright, Image.open(paths[1]) as still, Image.open(paths[2]) as glass:
        assert upright.height == 2 * upright.width and 512 <= upright.height <= 1024 and upright.mode == glass.mode == "RGB"
        assert getattr(still, "n_frames", 1) == 1 and still.convert("RGB").getpixel((30, 30)) == (0, 255, 0)
    for wrong in ("../secret.png", "gone.png", "", str(tmp_path / "secret.png"), "a\0b.png"):
        assert len(api("POST", "chat", {"request": "x", "graph": {}, "pictures": [wrong]}).data["notes"]) == 1 and not seen.pop()[2]
    api("POST", "chat", {"request": "x", "graph": {}})
    assert seen.pop()[1:] == ("auto", []) and "picture" not in question.split("Request:")[1]


def test_the_model_sees_what_a_person_sees(tmp_path, monkeypatch):
    """Scans with 16 bits are not white, and ink on nothing is not lost, whether it is black, white, grey or two of them."""
    from video_studio import assistant
    import numpy as np
    monkeypatch.setattr(folder_paths, "get_annotated_filepath", lambda name, *_: str(tmp_path / name))
    monkeypatch.setattr(folder_paths, "get_temp_directory", lambda: str(tmp_path))
    ramp = np.linspace(0, 65535, 64).astype(np.uint16)[None].repeat(64, 0)
    Image.fromarray(ramp).save(tmp_path / "scan.png")
    Image.fromarray(ramp).save(tmp_path / "scan.tiff")
    names = ["scan.png", "scan.tiff"]
    for ink, value in (("black", 0), ("white", 255)):
        for mode, ground, line in (("RGBA", (value,) * 3 + (0,), (value,) * 3 + (255,)), ("LA", (value, 0), (value, 255)), ("P", 0, 1)):
            drawing = Image.new(mode, (64, 64), ground)
            drawing.paste(line, (16, 16, 48, 48))
            if mode == "P":
                drawing.putpalette([value] * 6)
                drawing.info["transparency"] = 0
            names.append(f"{ink}-{mode}.png")
            drawing.save(tmp_path / names[-1])
    for name, inks in (("grey-808080.png", (128,)), ("grey-777777.png", (119,)), ("grey-c0c0c0.png", (192,)), ("both.png", (0, 255))):
        drawing = Image.new("RGBA", (64, 64), (inks[0],) * 3 + (0,))
        for ink, box in zip(inks, ((16, 16, 48, 40), (16, 40, 48, 48))):
            drawing.paste((ink,) * 3 + (255,), box)
        names.append(name)
        drawing.save(tmp_path / name)
    seen, notes = assistant.look(names)
    assert not notes and list(seen) == names
    for name, copy in seen.items():
        with Image.open(tmp_path / copy.removesuffix(" [temp]")) as shown:
            pixels = np.asarray(shown.convert("L")).astype(int)
        if "scan" in name:
            assert pixels[32, 2] < 20 and 110 < pixels[32, 32] < 145 and pixels[32, 61] > 235, name
        else:
            assert abs(pixels[32, 32] - pixels[4, 4]) > (60 if "c0c0c0" in name else 90), name
            assert name != "both.png" or abs(pixels[44, 32] - pixels[4, 4]) > 90


@pytest.mark.parametrize("brain, there, wanted", [("auto", "SL", "e4b"), ("auto", "S", "e2b"), ("small", "SL", "e2b"), ("large", "SL", "e4b"), ("large", "S", None), ("small", "L", None), ("auto", "", None)])
def test_the_chosen_model_gets_a_valid_question_with_the_pictures(comfy, tmp_path, monkeypatch, brain, there, wanted):  # noqa: F811
    from server import PromptServer
    loop, assistant = comfy
    models, sent = assistant.models, {}
    monkeypatch.setattr(folder_paths, "temp_directory", str(tmp_path))
    picture(tmp_path / "a.png")
    picture(tmp_path / "b.png")
    have = [brain_file[2] for letter, brain_file in (("S", models.BRAIN_SMALL), ("L", models.BRAIN_LARGE)) if letter in there]
    monkeypatch.setattr(models, "installed", lambda folder, path, repo=None: path in have)

    class Queue:
        def put(self, item):
            sent.update(item[2])

        def get_current_queue_volatile(self):
            return [], []

        def get_history(self, prompt_id):
            return {prompt_id: {"outputs": {"3": {"text": ["hi"]}}}}

        def delete_history_item(self, prompt_id):
            pass
    monkeypatch.setattr(PromptServer.instance, "prompt_queue", Queue(), raising=False)
    question = assistant.ask("system", "question", pictures=["a.png [temp]", "b.png [temp]"], brain=brain)
    if not wanted:
        with pytest.raises(assistant.AssistantError, match="not installed"):
            loop.run_until_complete(question)
        assert not sent
        return
    assert loop.run_until_complete(question) == "hi" and wanted in sent["1"]["inputs"]["clip_name"]
    links = [sent["2"]["inputs"][f"images.image{i}"] for i in (1, 2)]
    assert [sent[key]["inputs"]["image"] for key, _ in links] == ["a.png [temp]", "b.png [temp]"] and "images.image3" not in sent["2"]["inputs"]


@pytest.mark.parametrize("wrong", [{"brain": "huge"}, {"brain": 5}, {"brain": None}, {"brain": ["small"]}, {"pictures": "a.png"}, {"pictures": [5]}, {"pictures": ["a.png"] * 5}, {"pictures": None}])
def test_a_wrong_model_or_picture_list_is_named(api, wrong):  # noqa: F811
    reply = api("POST", "chat", {"request": "hi", "graph": {}} | wrong)
    assert refused(reply) and next(iter(wrong)) in reply.data["error"]


def test_each_model_of_the_agent_can_be_downloaded_alone(comfy, monkeypatch):  # noqa: F811
    models = comfy[1].models
    monkeypatch.setattr(models, "installed", lambda folder, path, repo=None: path == models.BRAIN_LARGE[2])
    assert models.missing("assistant") == [] and models.missing("assistant_large") == [] and models.missing("assistant_small") == [models.BRAIN_SMALL]
    monkeypatch.setattr(models, "installed", lambda *args: False)
    assert models.missing("assistant") == [models.BRAIN_SMALL] and models.missing("assistant_large") == [models.BRAIN_LARGE]


def test_the_place_of_the_agent_button_is_in_the_installed_frontend():
    package = pytest.importorskip("comfyui_frontend_package")
    place = "integrated-tab-bar-actions"
    assert place in (Path(__file__).parents[1] / "web" / "studio.js").read_text(encoding="utf-8")
    assert any(place in file.read_text(encoding="utf-8") for file in (Path(package.__file__).parent / "static" / "assets").glob("GraphView-*.js"))
