"""The cast: people, places and things that are saved once and look the same in every shot."""
import json
import os
import random
import time

import pytest
from PIL import Image

import folder_paths
from test_api import API, api, picture, refused, spoiled, wrong  # noqa: F401  the fixture and helpers of the other routes
from test_workflow import comfy, make_plan, validate  # noqa: F401
from video_studio import cast, models, plan, recipes

LOOKS = {"Mia": "a woman of 30 with short red hair and a yellow raincoat", "Mia Wong": "a girl of 8 in a blue dress.", "Robo-7": "a small rusty robot", "Zoë": "an old sailor", "राम": "a boy with a kite"}
CAST = [{"name": name, "words": words, "picture": ""} for name, words in LOOKS.items()]
VIDEO = {"request": "@Mia finds a robot", "quality": "standard", "shape": "landscape", "seconds": 8, "music": False}
FLUX = sorted(os.path.basename(path) for _, _, path in models.CAST)


def face(tmp_path, name="mia.png", folder="input"):
    picture(tmp_path / folder / name, (640, 400))
    return f"{API}media/{folder}/{name}"


def kinds(workflow):
    return [node["class_type"] for node in workflow.values()]


def texts(workflow):
    return [node["inputs"]["text"] for node in workflow.values() if node["class_type"] == "CLIPTextEncode" and node["_meta"]["title"] != "Avoid"]


@pytest.fixture
def only(monkeypatch, api):  # noqa: F811
    """only(names): just these model files are there."""
    return lambda names: monkeypatch.setattr(models, "installed", lambda folder, path, repo=None: os.path.basename(path) in names)


@pytest.fixture
def model(monkeypatch):
    """What the assistant is asked; it answers with `model.says`."""
    from video_studio import assistant

    class Asked(list):
        says = {"title": "Mia", "music": "piano for @Mia", "shots": [{"prompt": "Mia walks home. Mia's dog barks", "caption": "@Mia", "voice": "Here is @Mia."}, {"prompt": "@mia sleeps"}]}
    asked = Asked()

    async def answer(system, question, *more, **others):
        asked.append((system, question, *more))
        return asked.says if isinstance(asked.says, str) else json.dumps(asked.says)
    monkeypatch.setattr(assistant, "ask", answer)
    return asked


# ---------- the list ----------

def test_a_member_is_kept_changed_and_removed(api, tmp_path):  # noqa: F811
    assert api("GET", "cast").data == {"cast": []}
    src = face(tmp_path)
    api("POST", "cast", {"name": " Mia  Wong ", "words": "a girl\n in blue", "picture": src})
    found = api("POST", "cast", {"name": "ada", "words": "a cat"}).data["cast"]
    assert found == [{"name": "ada", "words": "a cat", "picture": ""}, {"name": "Mia Wong", "words": "a girl in blue", "picture": src}]
    assert api("GET", "cast").data["cast"] == json.loads((tmp_path / "output/video_studio/cast.json").read_text("utf-8")) == found
    again = api("POST", "cast", {"name": "MIA WONG", "words": "someone else"})
    assert refused(again) and "in the cast already" in again.data["error"] and api("GET", "cast").data["cast"] == found
    changed = api("POST", "cast", {"name": "Mia Wong", "words": "a girl in green", "change": True}).data["cast"]
    assert changed == [found[0], {"name": "Mia Wong", "words": "a girl in green", "picture": ""}]
    assert api("POST", "cast/remove", {"name": "ada"}).data["cast"] == changed[1:]
    assert api("POST", "cast/remove", {"name": "nobody"}).data["cast"] == changed[1:]


@pytest.mark.parametrize("name", ["Mia", "Robo-7", "O'Neil", "Zoë", "राम", "山田 太郎", "7", "x" * 40, "Müller-Lüdenscheidt", "Straße", "علی\u200cرضا", "ශ්\u200dරී"])
def test_these_names_work_and_are_found_in_a_text(api, name):  # noqa: F811
    assert api("POST", "cast", {"name": name, "words": "w"}).status == 200
    [member] = cast.members()
    for text in (f"@{name}", f"@{name}.", f"see @{name}, who", f"(@{name})", f"“@{name}”", f"@{name}'s hat", f"@{name}?!", f"@{name}\nx", f"@{name.upper()} runs" if len(name.upper()) == len(name) else f"@{name}"):
        assert [found["name"] for found in cast.named([member], text)] == [name], text
        assert "@" not in cast.bare(text, [member])


@pytest.mark.parametrize("name", ["", " ", "@Mia", "Mia.", "a@b", "a,b", "a/b", "a\\b", "x" * 41, "<b>", "\"", "a:b", "[a]", "a|b", "-", "' '", "\u200b", "a\u0000b", "\u202eabc", "Mr_X", "“Mia”", "«Mia»", "Mia…", "Mia。", "Mia！", "Mia（7）", "Mia 🎬", "Mia #2", "Mia & Leo", "Mia*", "$mia", "a=x", "\u200c", None, 5, ["Mia"], {}, True])
def test_these_names_are_refused(api, name):  # noqa: F811
    assert refused(api("POST", "cast", {"name": name, "words": "w"})) and cast.members() == []


def test_words_are_needed_and_the_picture_has_to_be_one(api, tmp_path):  # noqa: F811
    (tmp_path / "input/fake.png").write_text("no picture")
    for more in ({}, {"words": "  "}, {"words": 5}, *({"words": "w", "picture": src} for src in (API + "media/input/gone.png", API + "media/input/fake.png", API + "media/output/a.wav", API + "media/input/../../secret.png", "https://example.com/a.png", "//host/share/a.png", 5, ["a"]))):
        assert refused(api("POST", "cast", {"name": "Mia"} | more)), more
    assert api("POST", "cast", {"name": "Mia", "words": "x" * 300}).status == 200
    for length in (301, 5000):
        assert refused(api("POST", "cast", {"name": "Mia", "words": "y" * length, "change": True})) and cast.members()[0]["words"] == "x" * 300, "never half of it"


def test_a_name_is_the_same_in_every_case(api):  # noqa: F811
    api("POST", "cast", {"name": "Straße", "words": "a grey road"})
    assert refused(api("POST", "cast", {"name": "STRASSE", "words": "another one"}))
    assert cast.told("@STRASSE at night, @strasse", cast.members()) == "Straße at night, Straße. Straße: a grey road."
    assert api("POST", "cast", {"name": "STRASSE", "words": "a wet road", "change": True}).data["cast"] == [{"name": "Straße", "words": "a wet road", "picture": ""}], "the shots know it like this"
    assert api("POST", "cast/remove", {"name": "strasse"}).data["cast"] == []


def test_a_page_may_ask_again_when_the_answer_got_lost(api, tmp_path):  # noqa: F811
    zoe = {"name": "Zoe", "words": "a sailor", "picture": face(tmp_path)}
    assert [api("POST", "cast", zoe).data["cast"] for _ in range(2)] == [[zoe]] * 2
    assert refused(api("POST", "cast", zoe | {"words": "a singer"})) and refused(api("POST", "cast", zoe | {"picture": ""}))


def test_a_picture_that_is_gone_is_told_by_name_and_before_a_download(api, only, tmp_path):  # noqa: F811
    mia = {"name": "Mia", "words": "a woman", "picture": face(tmp_path)}
    api("POST", "cast", mia)
    os.remove(tmp_path / "input/mia.png")
    only([])
    shot = {"text": "@Mia runs", "quality": "standard", "width": 640, "height": 480}
    for request in (("cast", mia | {"words": "an old woman", "change": True}), ("task", shot | {"kind": "shot"}), ("task", shot | {"kind": "picture"}), ("plan", VIDEO), ("create", VIDEO)):
        reply = api("POST", *request)
        assert refused(reply) and "picture of Mia is gone" in reply.data["error"] and "needs" not in reply.data, request
    assert "picture of this member is gone" in api("POST", "cast/describe", {"picture": mia["picture"]}).data["error"]
    assert "picture of Mia is gone" in api("POST", "cast/describe", {"picture": mia["picture"], "name": "Mia"}).data["error"]


@pytest.mark.parametrize("name, sent", [("Zoë", "ZOE\u0308"), ("Mia Wong", " mia  Wong "), ("İpek", "ipek")])
def test_a_member_is_removed_however_its_name_is_written(api, name, sent):  # noqa: F811
    api("POST", "cast", {"name": name, "words": "w"})
    assert api("POST", "cast/remove", {"name": sent}).data == {"cast": []}


def test_nobody_is_removed_without_a_name(api):  # noqa: F811
    found = api("POST", "cast", {"name": "None", "words": "w"}).data
    assert all(refused(api("POST", "cast/remove", junk)) for junk in ({}, {"name": None}, {"name": " "}, {"name": 7})) and api("GET", "cast").data == found


def test_the_same_download_can_be_asked_for_again(api, monkeypatch):  # noqa: F811
    """The answer to the first press can get lost. Another download has to wait."""
    from video_studio import routes
    began = []
    monkeypatch.setattr(models, "download", lambda what, *_: (began.append(what), time.sleep(1)))
    [first, again, other] = api.all([("POST", "download", {"tools": ["cast"]}), ("POST", "download", {"tools": ["cast"]}), ("POST", "download", {"tools": ["voice"]})])
    routes.download["running"] = False
    assert first.data == again.data == {"started": True} and refused(other) and "already running" in other.data["error"]
    assert began == ["cast"]


def test_junk_never_breaks_the_list(api, tmp_path):  # noqa: F811
    body = {"name": "Mia", "words": "a woman", "picture": face(tmp_path), "change": True}
    requests = [("POST", path, junk) for path in ("cast", "cast/remove", "cast/describe") for junk in spoiled(body)]
    assert wrong(requests, api.all(requests)) == []
    assert all(isinstance(member[key], str) for member in api("GET", "cast").data["cast"] for key in ("name", "words", "picture"))


def test_pages_that_save_at_once_all_keep_their_members(api):  # noqa: F811
    replies = api.all([("POST", "cast", {"name": f"Extra {i}", "words": "w"}) for i in range(60)], 20)
    assert len(api("GET", "cast").data["cast"]) == cast.MOST == [reply.status for reply in replies].count(200)
    assert all("full" in reply.data["error"] for reply in replies if reply.status != 200)
    assert api("POST", "cast", {"name": cast.members()[0]["name"], "words": "changed", "change": True}).status == 200, "a full cast can still be changed"


@pytest.mark.parametrize("text", ["", "{", "{}", "[1]", '[{"name": "Mia"}]', '[{"name": "", "words": "", "picture": ""}]', "[" * 100_000, "\u0000"])
def test_a_damaged_list_is_told_and_never_overwritten(api, tmp_path, text):  # noqa: F811
    file = tmp_path / "output/video_studio/cast.json"
    file.parent.mkdir()
    file.write_text(text)
    for request in (("GET", "cast"), ("POST", "cast", {"name": "Mia", "words": "w"}), ("POST", "cast/remove", {"name": "Mia"})):
        reply = api(*request)
        assert refused(reply) and "damaged" in reply.data["error"]
    assert file.read_text() == text
    assert api("POST", "task", {"kind": "shot", "text": "a cat", "width": 640, "height": 480}).status == 200, "work without the cast goes on"


# ---------- the names in a text ----------

@pytest.mark.parametrize("text, names", [
    ("a cat", []), ("Mia runs", []), ("@Mia runs", ["Mia"]), ("@MIA and @mia", ["Mia"]), ("@Mia Wong and @Mia", ["Mia Wong", "Mia"]), ("@Miami", []), ("@Mia_", []), ("@Mia2", []),
    ("mail me@Mia now", []), ("me.@Mia", ["Mia"]), ("@@Mia", ["Mia"]), ("@ Mia", []), ("@Bob", []), ("@Mia  Wong", ["Mia Wong"]), ("@Mia\nWong", ["Mia Wong"]), ("@Robo-7", ["Robo-7"]), ("@Robo-77", []), ("@Zoë", ["Zoë"]), ("@Zoe\u0308", ["Zoë"]),
    ("@राम", ["राम"]), ("@रामा", []), ("@Mia@Zoë", ["Mia"]), ("", []), ("@", []),
])
def test_who_is_named(text, names):
    assert [member["name"] for member in cast.named(CAST, text)] == names


def test_a_model_reads_plain_names_and_how_they_look():
    assert cast.told("@Mia meets @ROBO-7", CAST) == f"Mia meets Robo-7. Mia: {LOOKS['Mia']}. Robo-7: {LOOKS['Robo-7']}."
    assert cast.told("@Mia Wong sleeps!", CAST) == "Mia Wong sleeps! Mia Wong: a girl of 8 in a blue dress."
    assert cast.told("Ask @Bob or a@Mia", CAST) == "Ask @Bob or a@Mia"
    assert cast.told("@Mia meets @Zoë", CAST, [CAST[3]]) == f"Mia meets Zoë. Mia: {LOOKS['Mia']}. Zoë looks as in image 1: an old sailor."


def test_any_text_keeps_all_but_the_signs():
    pick = random.Random(7)
    pieces = ["@Mia", "@mia wong", "@Robo-7", "@Zoë", "@राम", "@Bob", "Mia", " ", " ", ".", ", ", "é", "7", "_", "-", "'s", "\n", "@"]
    for _ in range(3000):
        text = "".join(pick.choices(pieces, k=pick.randint(0, 9)))
        who = cast.named(CAST, text)
        plain, told = cast.bare(text, CAST), cast.told(text, CAST)
        assert plain.replace("@", "").lower() == text.replace("@", "").lower(), text
        assert (told == text) == (not who), text
        assert len({member["name"] for member in who}) == len(who), text
        for member in who:
            assert f"@{member['name']}".lower() in text.lower() and told.count(member["words"].rstrip(".")) == 1, text


def test_the_assistant_may_forget_the_sign():
    who = CAST[:2]
    assert cast.tagged("Mia Wong hugs Mia. Miami, @Mia, mia, me@Mia, Mia's hat", who) == "@Mia Wong hugs @Mia. Miami, @Mia, mia, me@Mia, @Mia's hat"
    assert cast.tagged("Mia", []) == "Mia"
    who = [{"name": name, "words": "w", "picture": ""} for name in ("red car", "Robot", "Robot 1", "Zoë", "Leo-Ann", "Leo")]
    for text, wanted in (("Red car stops. A red car, a RED CAR", "@Red car stops. A @red car, a RED CAR"), ("Robot 10, Robot 1", "@Robot 10, @Robot 1"), ("Zoe\u0308", "@Zoë"), ("Leo-Annette", "@Leo-Annette"), ("@red Car and @bob", "@red Car and @bob")):
        assert cast.tagged(text, who) == wanted
    pick = random.Random(3)
    for _ in range(3000):
        text = "".join(pick.choices(["Red car", "@red car", "robot", "Robot 1", "Leo", "Leo-Ann", " ", " ", ".", "-", "0", "@", "x"], k=pick.randint(0, 9)))
        once = cast.tagged(text, who)
        assert cast.tagged(once, who) == once and cast.bare(once, who).lower() == cast.bare(text, who).lower(), text


def test_the_users_own_words_get_no_sign(api, model):  # noqa: F811
    """A robot in a text of the user need not be @robot, also when the assistant makes that shot again or finds no plan."""
    api("POST", "cast", {"name": "robot", "words": "a small rusty robot"})
    own, more = "A factory hall where a robot arm welds a car", "@robot rolls along the street"
    project = {"at": 0, "shots": [{"id": str(i), "start": i * 5, "duration": 5, "prompt": text} for i, text in enumerate((own, more))]}
    model.says = {"reply": "ok", "ops": [{"op": "redo", "clip": 1}, {"op": "redo", "clip": 2, "prompt": "The robot rolls on"}, {"op": "new_shot", "prompt": "A robot sleeps"}]}
    assert [op["prompt"] for op in api("POST", "edit_project", {"request": "do shot 1 again", "project": project}).data["ops"]] == [own, "The @robot rolls on", "A @robot sleeps"]
    model.says = "I cannot do that"
    asked = "@robot walks past a shop with robot toys"
    assert api("POST", "plan", VIDEO | {"request": asked, "quality": "small"}).data["plan"]["shots"][0]["prompt"] == asked


ROBOT, OWN = "@robot walks past a shop with robot toys", "A factory hall where a robot arm welds a car. " + "Sparks fly and people watch. " * 10


@pytest.mark.parametrize("request_, shots, op, wanted", [
    ("make shot 1 again with @robot", ["The robot waters the flowers"], {"op": "redo", "clip": 1}, "The @robot waters the flowers"),  # only the request says who it is
    ("make shot 1 again with @robot", ["The robot waters the flowers"], {"op": "redo", "clip": 1, "prompt": "The robot waters  the flowers"}, "The @robot waters the flowers"),
    ("make shot 1 again, @robot is too small", [ROBOT], {"op": "redo", "clip": 1}, ROBOT),
    (ROBOT, ["a street"], {"op": "new_shot", "prompt": ROBOT}, ROBOT),  # the request itself
    ("do shot 1 again", [OWN.strip(), "@robot rolls"], {"op": "redo", "clip": 1, "prompt": OWN[:200]}, OWN.strip()),  # as much as the assistant has read of it
    ("do shot 1 again", [f"{OWN}A child waves", f"{OWN}The @robot falls"], {"op": "redo", "clip": 1, "prompt": OWN[:200]}, f"{OWN}A child waves"),  # the other shot begins like it
    ("do shot 1 again", [OWN[:200].strip(), f"{OWN}The @robot falls"], {"op": "redo", "clip": 1}, OWN[:200].strip()),
    ("one more like it", [f"{OWN}The @robot falls"], {"op": "new_shot", "prompt": OWN[:200]}, f"{OWN}The @robot falls"),
])
def test_the_request_decides_about_the_users_own_words(api, model, request_, shots, op, wanted):  # noqa: F811
    api("POST", "cast", {"name": "robot", "words": "a small rusty robot"})
    model.says = {"reply": "ok", "ops": [op]}
    project = {"at": 0, "shots": [{"id": str(i), "start": i * 5, "duration": 5, "prompt": text} for i, text in enumerate(shots)]}
    assert api("POST", "edit_project", {"request": request_, "project": project}).data["ops"][0]["prompt"] == wanted


def test_the_request_stays_as_it_is_in_a_plan_and_in_the_chat(api, model):  # noqa: F811
    api("POST", "cast", {"name": "robot", "words": "a small rusty robot"})
    model.says = {"title": "t", "shots": [{"prompt": ROBOT}, {"prompt": "A robot sleeps"}]}
    assert [shot["prompt"] for shot in api("POST", "plan", VIDEO | {"request": ROBOT, "quality": "small"}).data["plan"]["shots"]][:2] == [ROBOT, "A @robot sleeps"]
    for request, history, film, wanted in ((ROBOT, [], ROBOT, ROBOT), ("yes, make it", [{"role": "user", "text": ROBOT}], ROBOT, ROBOT), (ROBOT, [], "A robot walks past a shop", "A @robot walks past a shop")):
        model.says = {"reply": "ok", "ops": [{"op": "make_video", "request": film, "seconds": 10}]}
        assert api("POST", "chat", {"request": request, "history": history, "graph": {}}).data["ops"][0]["request"] == wanted


@pytest.mark.parametrize("text", ["Zoe\u0308 walks", "\u0958\u0932\u092e on a table", "\u212b"])
def test_the_letters_of_a_text_without_a_name_stay(text):
    assert cast.tagged(text, []) == cast.tagged(text, CAST[:1]) == cast.bare(text, CAST) == cast.told(text, CAST) == text


@pytest.mark.parametrize("name, typed", [("İpek", "ipek"), ("İpek", "i\u0307pek"), ("İpek", "IPEK"), ("Işık", "ışık"), ("Irmak", "ırmak"), ("ALİ", "ali"), ("Straße", "STRASSE"), ("STRASSE", "straße"), ("Straße", "STRA\u1e9eE"), ("ΟΔΟΣ", "οδος"), ("Οδος", "ΟΔΟΣ")])
def test_every_way_to_write_a_letter_is_found(name, typed):
    member = {"name": name, "words": "w", "picture": ""}
    for text in (f"@{typed}", f"see @{typed}, who"):
        assert cast.named([member], text) == [member] and cast.bare(text, [member]) == text.replace(f"@{typed}", name)
    assert cast.named([member], f"@{typed}x") == cast.named([member], f"x@{typed}") == cast.named([member], f"@{typed[:-1]}") == []


def test_a_text_full_of_signs_is_no_trouble():
    many = [{"name": f"{'Abcdefghij klmnopqr stuvwxyz abcdefgh'[:36]} {i:02}", "words": "w", "picture": ""} for i in range(50)]
    for text in ("@" * 8000, "@ " * 4000, "@abcdefghij " * 660):
        began = time.perf_counter()
        assert cast.named(many, text) == [] and cast.told(text, many) == cast.tagged(text, many) == text
        assert time.perf_counter() - began < 3  # it was a quarter of a minute


def test_the_looks_have_no_sign_either():
    assert cast.told("@Mia waves", [{"name": "Mia", "words": "a girl on the shoulders of @Leo", "picture": ""}]) == "Mia waves. Mia: a girl on the shoulders of Leo."


def test_a_long_shot_is_made_again_with_all_its_words(api, model):  # noqa: F811
    prompt = "Wide shot of a harbor at sunrise. " + "Fishing boats, nets and gulls. " * 9 + "At the end @Leo waves"
    model.says = {"reply": "Again.", "ops": [{"op": "redo", "clip": 1}]}
    found = api("POST", "edit_project", {"request": "do shot 1 again", "project": {"at": 0, "shots": [{"id": "a", "start": 0, "duration": 5, "prompt": prompt}]}}).data
    assert found["ops"][0]["prompt"] == prompt and len(model[0][1]) < 600, "the assistant reads the beginning"


# ---------- the workflows ----------

@pytest.fixture
def flux(comfy, monkeypatch, tmp_path):  # noqa: F811
    """ComfyUI's own check of a workflow, with the files of the cast in its lists."""
    listed = folder_paths.get_filename_list
    monkeypatch.setattr(folder_paths, "get_filename_list", lambda folder: [*listed(folder), *(os.path.basename(path) for kind, _, path in models.CAST if kind == folder)])
    monkeypatch.setattr(folder_paths, "input_directory", str(tmp_path / "input"))
    return lambda workflow: validate(comfy[0], workflow)


def seen(tmp_path, *names):
    return [{"name": name, "words": f"looks like {name}", "picture": face(tmp_path, f"{name}.png")} for name in names]


@pytest.mark.parametrize("shape", ["landscape", "portrait", "square"])
@pytest.mark.parametrize("quality", ["standard", "sound"])
def test_a_shot_begins_with_a_picture_of_its_cast(flux, tmp_path, quality, shape):
    who, made = seen(tmp_path, "Ada", "Ben"), make_plan(3)
    for shot, words in zip(made["shots"], ("@Ben meets @ada", "a cat", "@Ada sleeps")):
        shot["prompt"] = words
    workflow = recipes.build_workflow(made, quality, shape, False, 7, cast=who)
    valid, error, _, problems = flux(workflow)
    assert valid and not problems, (error, problems)
    found = kinds(workflow)
    assert found.count("Flux2Scheduler") == found.count("KSamplerSelect") - (quality == "sound") * kinds(recipes.build_workflow(make_plan(3), quality, shape, False, 7)).count("KSamplerSelect") == 1, "one loader for all"
    assert found.count("LoadImage") == 2 and found.count("EmptyFlux2LatentImage") == 2 and found.count("ReferenceLatent") == 2 * (2 + 1)
    first = next(text for text in texts(workflow) if "image 1" in text)
    assert first == "Ben meets Ada. Ben looks as in image 1: looks like Ben. Ada looks as in image 2: looks like Ada."
    assert "Ben meets Ada. Ben: looks like Ben. Ada: looks like Ada." in texts(workflow) and "a cat" in texts(workflow)
    size = recipes.QUALITIES[quality]["sizes"][shape]
    assert all([node["inputs"]["width"], node["inputs"]["height"]] == list(size) for node in workflow.values() if node["class_type"] in ("Flux2Scheduler", "EmptyFlux2LatentImage"))
    timeline = json.loads(next(node["inputs"]["timeline"] for node in workflow.values() if node["class_type"] == "VideoStudioTimeline"))
    assert [clip["prompt"] for clip in timeline["clips"]] == ["@Ben meets @ada", "a cat", "@Ada sleeps"], "to make it again with the cast as it is then"


def test_the_pictures_reach_the_model_in_the_order_of_the_text(flux, tmp_path):
    workflow = recipes.shot_workflow("@Eve, @Dan, @Cid, @Ben, @Ada", "standard", 1280, 704, 3, 7, cast=seen(tmp_path, "Ada", "Ben", "Cid", "Dan", "Eve"))
    assert flux(workflow)[0]
    for side in ("positive", "negative"):
        node, order = workflow[next(node for node in workflow.values() if node["class_type"] == "CFGGuider")["inputs"][side][0]], []
        while node["class_type"] == "ReferenceLatent":
            source = workflow[node["inputs"]["latent"][0]]
            while source["class_type"] != "LoadImage":
                source = workflow[next(value for value in source["inputs"].values() if isinstance(value, list) and workflow[value[0]]["class_type"] != "VAELoader")[0]]
            order.insert(0, source["inputs"]["image"])
            node = workflow[node["inputs"]["conditioning"][0]]
        assert order == [f"{name}.png [input]" for name in ("Eve", "Dan", "Cid", "Ben")], "four at most"
    drawn = next(text for text in texts(workflow) if "image 1" in text)
    assert "Ben looks as in image 4:" in drawn and drawn.endswith("Ada: looks like Ada."), "the fifth one by words"


@pytest.mark.parametrize("quality", ["small", "best"])
def test_a_model_without_a_start_picture_gets_the_words(flux, tmp_path, quality):
    who = seen(tmp_path, "Ada")
    for workflow in (recipes.shot_workflow("@Ada runs", quality, 832, 480, 3, 7, cast=who), recipes.picture_workflow("@Ada runs", quality, 832, 480, 7, who)):
        assert flux(workflow)[0] and "LoadImage" not in kinds(workflow) and "Ada runs. Ada: looks like Ada." in texts(workflow)


def test_the_users_own_picture_wins(flux, tmp_path):
    who, made = seen(tmp_path, "Ada"), make_plan(2)
    made["shots"][0] |= {"prompt": "@Ada runs", "picture": "Ada.png [input]"}
    for workflow in (recipes.shot_workflow("@Ada runs", "standard", 1280, 704, 3, 7, "Ada.png [input]", who), recipes.build_workflow(made, "standard", "landscape", False, 7, cast=who)):
        assert flux(workflow)[0] and "ReferenceLatent" not in kinds(workflow) and "Ada runs. Ada: looks like Ada." in texts(workflow)


@pytest.mark.parametrize("quality", list(recipes.QUALITIES))
def test_without_a_name_nothing_is_different(tmp_path, quality):
    who, text = seen(tmp_path, "Ada"), "Ada and a@Ada and @Adam"
    made = make_plan(2)
    assert recipes.build_workflow(made, quality, "square", True, 7, cast=who) == recipes.build_workflow(made, quality, "square", True, 7)
    assert recipes.shot_workflow(text, quality, 640, 640, 3, 7, cast=who) == recipes.shot_workflow(text, quality, 640, 640, 3, 7)
    assert recipes.picture_workflow(text, quality, 640, 640, 7, who) == recipes.picture_workflow(text, quality, 640, 640, 7)


def test_a_drawing_is_the_picture_the_shot_will_begin_with(flux, tmp_path):
    workflow = recipes.picture_workflow("@Ada runs", "standard", 1280, 704, 7, seen(tmp_path, "Ada"))
    assert flux(workflow)[0] and "SamplerCustomAdvanced" in kinds(workflow) and not {"KSampler", "KSamplerAdvanced", "CreateVideo"} & set(kinds(workflow))
    assert [node["inputs"]["unet_name"] for node in workflow.values() if node["class_type"] == "UNETLoader"] == ["flux-2-klein-4b-fp8.safetensors"]


# ---------- the routes ----------

def test_a_shot_asks_for_the_models_it_needs(api, only, tmp_path):  # noqa: F811
    api("POST", "cast", {"name": "Mia", "words": "a woman", "picture": face(tmp_path)})
    shot = {"kind": "shot", "text": "@Mia runs", "quality": "standard", "width": 1280, "height": 704}
    video = [os.path.basename(path) for _, _, path in models.files_for("standard", False)]
    only([])
    both = api("POST", "task", shot).data
    assert both == {"error": both["error"], "missing": sorted([*video, *FLUX]), "size": "38.7 GB", "needs": {"tools": ["cast"], "quality": "standard", "music": False}}, "as large as Hugging Face says: 10.0 + 6.74 + 1.41 + 8.09, and 4.07 + 8.045 + 0.34"
    assert "7 model files" in both["error"]
    drawing = api("POST", "task", shot | {"kind": "picture"}).data
    assert drawing == {"error": drawing["error"], "missing": FLUX, "size": "12.5 GB", "needs": {"tools": ["cast"]}}
    assert api("POST", "task", shot | {"quality": "small"}).data["needs"] == {"tools": [], "quality": "small", "music": False}
    assert api("POST", "task", shot | {"picture": face(tmp_path, "own.png")}).data["needs"]["tools"] == []
    only(video)
    assert api("POST", "task", shot).data["missing"] == FLUX and "workflow" in api("POST", "task", shot | {"text": "a cat"}).data
    only(FLUX)
    assert "workflow" in api("POST", "task", shot | {"kind": "picture"}).data and api("POST", "task", shot).data["missing"] == sorted(video)
    assert api("POST", "task", {"kind": "upscale", "src": API + "media/output/a.wav", "seconds": 1}).data["needs"] == {"tools": ["upscale"]}
    assert api("POST", "models", both["needs"]).status == 200, "what a page sends to look at the download"


def test_a_video_asks_for_the_models_before_the_planning(api, only, model, tmp_path):  # noqa: F811
    api("POST", "cast", {"name": "Mia", "words": "a woman", "picture": face(tmp_path)})
    only([])
    first = api("POST", "create", VIDEO | {"voice": "Zoey"})
    assert first.status == 400 and first.data["needs"] == {"quality": "standard", "music": False, "tools": ["voice", "cast"]} and "not downloaded yet" in first.data["error"] and first.data["size"] == "38.8 GB"
    assert set(FLUX) < set(first.data["missing"]) and api("POST", "plan", VIDEO).data["size"] == "38.7 GB", "all at once, not one after the other"
    assert models.Needed(models.TOOL_FILES["voice"][-2:]).lack["size"] == "", "nobody knows how small"
    only([os.path.basename(path) for _, _, path in models.files_for("standard", False)])
    for path in ("plan", "create"):
        reply = api("POST", path, VIDEO)
        assert reply.status == 400 and (reply.data["missing"], reply.data["needs"]) == (FLUX, {"tools": ["cast"]}) and "remove the picture" in reply.data["error"]
    own = face(tmp_path, "own.png")
    assert not model
    assert api("POST", "create", VIDEO | {"plan": {"shots": [{"prompt": "@Mia runs", "seconds": 4, "picture": own}]}}).status == 200
    assert refused(api("POST", "create", VIDEO | {"plan": {"shots": [{"prompt": "@Mia runs", "seconds": 4, "picture": own}, {"prompt": "@Mia sleeps", "seconds": 4}]}}))


def test_a_picture_that_is_gone_is_told_with_the_name(api, model, tmp_path):  # noqa: F811
    api("POST", "cast", {"name": "Mia", "words": "a woman", "picture": face(tmp_path)})
    os.remove(tmp_path / "input/mia.png")
    shot = {"kind": "shot", "text": "@Mia runs", "quality": "standard", "width": 1280, "height": 704}
    for request in (("task", shot), ("task", shot | {"kind": "picture"}), ("plan", VIDEO), ("create", VIDEO)):
        reply = api("POST", *request)
        assert refused(reply) and "The picture of Mia is gone" in reply.data["error"]
    assert not model and api("POST", "task", shot | {"quality": "small"}).status == 200, "the words are enough there"


def test_the_planner_knows_the_looks_and_the_plan_keeps_the_names(api, model, tmp_path):  # noqa: F811
    api("POST", "cast", {"name": "Mia", "words": "a woman in yellow.", "picture": face(tmp_path)})
    api("POST", "cast", {"name": "Drone", "words": "a toy"})
    direct = {"camera": "drone", "film": "35mm film"}
    made = api("POST", "create", VIDEO | {"request": "@MIA and her @drone", "direct": direct}).data
    question = model[0][1]
    assert "@Mia: a woman in yellow." in question and "@Drone: a toy." in question and "do not describe how they look" in question
    shots = made["plan"]["shots"]
    assert [plan.parted(shot["prompt"])[0] for shot in shots] == ["@Mia walks home. @Mia's dog barks", "@mia sleeps"] and all(len(plan.parted(shot["prompt"])[1]) == 2 for shot in shots)
    assert (shots[0]["caption"], shots[0]["voice"], made["plan"]["music"]) == ("Mia", "Here is Mia.", "piano for Mia")
    assert all("@" not in text for text in texts(made["workflow"])) and kinds(made["workflow"]).count("ReferenceLatent") == 4
    api("POST", "plan", VIDEO | {"request": "a robot"})
    assert "The cast" not in model[1][1]


def test_the_editors_assistant_knows_them_too(api, model):  # noqa: F811
    api("POST", "cast", {"name": "Mia", "words": "a woman in yellow"})
    project = {"at": 0, "shots": [{"id": "a", "start": 0, "duration": 4, "name": "x.mp4", "prompt": "@Mia runs", "selected": False}]}
    model.says = {"reply": "@Mia sleeps now", "ops": [{"op": "redo", "clip": 1, "prompt": "Mia sleeps"}, {"op": "new_shot", "prompt": "Mia wakes up"}, {"op": "title", "text": "@Mia"}, {"op": "voice", "text": "Good night, @Mia"}, {"op": "music", "prompt": "for @Mia"}]}
    found = api("POST", "edit_project", {"request": "let her sleep", "project": project}).data
    assert "@Mia: a woman in yellow" in model[0][1] and found["reply"] == "Mia sleeps now"
    assert [op.get("prompt") or op.get("text") for op in found["ops"]] == ["@Mia sleeps", "@Mia wakes up", "Mia", "Good night, Mia", "for Mia"]
    model.says = {"title": "@Mia", "music": "@Mia's song", "shots": [{"clip": 1, "caption": "This is @Mia"}]}
    found = api("POST", "auto_edit", {"request": "a film", "project": project, "music": True}).data
    assert found["reply"] == "Mia is ready." and "@" not in json.dumps(found)


def test_the_agent_proposes_a_video_with_the_names(api, model, monkeypatch):  # noqa: F811
    from video_studio import assistant
    monkeypatch.setattr(assistant, "templates", dict)
    api("POST", "cast", {"name": "Mia", "words": "a woman in yellow"})
    model.says = {"reply": "A film.", "ops": [{"op": "make_video", "request": "Mia dances in Miami"}]}
    for more in ({"request": "a video of @mia"}, {"request": "now a video of her", "history": [{"role": "user", "text": "This is @Mia"}]}):
        assert api("POST", "chat", {"graph": {}} | more).data["ops"][0]["request"] == "@Mia dances in Miami"
    assert api("POST", "chat", {"graph": {}, "request": "a video of Mia"}).data["ops"][0]["request"] == "Mia dances in Miami"


def test_the_assistant_describes_a_picture(api, model, tmp_path):  # noqa: F811
    src = face(tmp_path)
    model.says = " A woman\nin yellow. " + "x" * 400
    reply = api("POST", "cast/describe", {"picture": src})
    assert reply.data["words"].startswith("A woman in yellow. x") and len(reply.data["words"]) == 300
    moments = [Image.new("RGB", (64, 40), color) for color in ("red", "blue", "green")]
    moments[0].save(tmp_path / "input/dance.gif", save_all=True, append_images=moments[1:])
    assert api("POST", "cast/describe", {"picture": f"{API}media/input/dance.gif"}).status == 200
    for (*_, pictures), original in zip(model, ("mia.png", "dance.gif")):  # the model sees one picture: the first moment, as in the drawing
        [name] = pictures
        with Image.open(folder_paths.get_annotated_filepath(name)) as seen, Image.open(tmp_path / "input" / original) as first:
            assert getattr(seen, "n_frames", 1) == 1 and seen.size == first.size
            assert all(abs(a - b) < 4 for a, b in zip(seen.convert("RGB").getpixel((5, 5)), first.convert("RGB").getpixel((5, 5))))
    model.says = "  "
    assert refused(api("POST", "cast/describe", {"picture": src})) and refused(api("POST", "cast/describe", {"picture": API + "media/input/gone.png"}))


def test_a_missing_assistant_can_be_downloaded(api, only):  # noqa: F811
    only([])
    reply = api("POST", "edit_project", {"request": "make it warm", "project": {"at": 0, "shots": []}})
    assert reply.status == 400 and reply.data["needs"] == {"tools": ["assistant"]} and reply.data["size"] == "5.2 GB" and len(reply.data["missing"]) == 1
