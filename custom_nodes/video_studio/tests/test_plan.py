import json

import pytest

from video_studio import plan, timeline as tl

GOOD = {"title": "Robot", "look": "Cinematic", "music": "piano", "shots": [{"prompt": f"shot {i}", "transition": "wipe", "animation": "zoom_in", "caption": "Hi" if i == 0 else ""} for i in range(3)]}


def clean(reply, total=14, longest=5):
    result, notes = plan.clean_plan(reply, "a robot", total, longest)
    assert result["shots"] and all(shot["prompt"] and 0 < shot["seconds"] <= longest for shot in result["shots"])
    assert result["look"] in tl.LOOKS
    return result, notes


@pytest.mark.parametrize("wrap", ["{}", "Sure! Here it is:\n```json\n{}\n```\nEnjoy", "{{\"note\": 1}} {}", "<think>{{ hmm }}</think>{}"])
def test_plan_is_found_inside_other_text(wrap):
    result, notes = clean(wrap.format(json.dumps(GOOD)))
    assert [shot["prompt"] for shot in result["shots"]] == ["shot 0", "shot 1", "shot 2"]
    assert result["look"] == "cinematic" and result["shots"][0]["animation"] == "zoom in" and notes == []


def test_cut_off_reply_keeps_its_complete_shots():
    text = json.dumps(GOOD)
    result, notes = clean(text[:text.index("shot 2")])
    assert [shot["prompt"] for shot in result["shots"]] == ["shot 0", "shot 1"]
    assert "2 of the 3 shots" in notes[0]


@pytest.mark.parametrize("reply", [
    "", "null", "[]", "{}", "no idea", "{" * 5000, "[" * 5000, '{"a":' * 5000, "x" * 1_000_000, '{"shots": null}', '{"shots": [1, null, "a", {}]}', '{"shots": [{"prompt": 5}]}',
    '{"shots": [{"prompt": "  "}]}', '{"shots": {"prompt": 1}}', "\ud83d\ude00", '{"shots": [{"prompt": NaN}]}',
])
def test_useless_replies_fall_back_to_the_request(reply):
    result, notes = clean(reply)
    assert [shot["prompt"] for shot in result["shots"]] == ["a robot"] and notes


@pytest.mark.parametrize("field", ["title", "look", "music"])
@pytest.mark.parametrize("value", [None, 5, [], {}, "", "  ", "x" * 10000])
def test_wrong_fields_get_defaults(field, value):
    result, _ = clean(json.dumps(GOOD | {field: value}))
    assert isinstance(result[field], str) and 0 < len(result[field]) <= 400


@pytest.mark.parametrize("total", [1, 5, 5.5, 10, 30, 60, 120])
def test_length_matches_the_request(total):
    shots = [{"prompt": "a"}] * 60
    result, _ = clean(json.dumps({"shots": shots}), total)
    count = len(result["shots"])
    assert sum(shot["seconds"] for shot in result["shots"]) - 0.5 * (count - 1) == pytest.approx(total)


def test_plan_timeline_places_captions_and_music():
    result, _ = clean(json.dumps(GOOD))
    data = plan.plan_timeline(result, (832, 480), 16, [5, 5, 5], "$3")
    spans, total = tl.layout(data)
    assert [item["src"] for item in data["clips"]] == ["$0", "$1", "$2"]
    assert data["clips"][0]["transition"]["type"] == "none" and data["clips"][1]["transition"]["type"] == "wipe"
    assert data["titles"][0]["text"] == "Hi" and data["titles"][0]["start"] == 0
    assert data["audio"][0]["src"] == "$3" and data["audio"][0]["out"] == total / 16
