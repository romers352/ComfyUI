"""The cast: people, places and things that look the same in every shot. A text names them with an @, as in "@Mia waters the flowers"."""
import json
import os
import unicodedata
from itertools import accumulate

import folder_paths

from . import project
from .plan import _text

DESCRIBE_SYSTEM = "You describe how somebody or something looks, so that a painter who has never seen it can paint it. Answer with one sentence in English of at most 35 words and nothing else: kind and age, build, hair or fur, clothes, colors and marks. No name, no action, no background."
MOST = 50
REFERENCES = 4  # pictures that FLUX.2 [klein] looks at for one drawing
JOINERS = "\u200c\u200d"  # not to be seen, inside names in Persian or Sinhala


def _file():
    return os.path.join(folder_paths.get_output_directory(), project.FOLDER, "cast.json")


def members():
    """[{name, words, picture}] in the order of their names. `picture` is the address of a file, or empty."""
    try:
        with project.saving, open(_file(), encoding="utf-8") as file:
            found = json.load(file)
    except FileNotFoundError:
        return []
    except (ValueError, RecursionError):
        found = None
    if not isinstance(found, list) or not all(isinstance(item, dict) and item.get("name") and all(isinstance(item.get(key), str) for key in ("name", "words", "picture")) for item in found):
        raise ValueError(f"The cast cannot be read. Its file is damaged: {_file()}")  # it is not taken for empty, or the next save would replace it
    return found


def save(name, words, picture=None, change=False):
    """Add a member, or change the one with this name, which stays as it is written. Returns the whole cast."""
    name, words = _clean(name), _text(words, 301)
    if len(name) > 40 or not all(sign in " '-" or (sign != "_" and _in_word(sign)) for sign in name) or not any(unicodedata.category(sign)[0] in "LN" for sign in name):  # the other signs can follow a name in a text
        raise ValueError("Give it a name of at most 40 letters or numbers, without signs such as @ or a full stop")
    if not words or len(words) > 300:
        raise ValueError(f"Say in a few words what {name} looks like, in at most 300 letters")
    member = {"name": name, "words": words, "picture": picture or ""}
    if picture:
        picture_of(member)
    with project.saving:
        cast = members()
        same = next((other for other in cast if _same(other["name"], name)), None)
        if same == member:
            return cast  # a page asks again when the first answer got lost
        if same and not change:
            raise ValueError(f"{same['name']} is in the cast already")
        others = [other for other in cast if other is not same]
        if len(others) >= MOST:
            raise ValueError(f"The cast is full: it has {MOST} members")
        cast = sorted([*others, member | {"name": (same or member)["name"]}], key=lambda one: one["name"].lower())
        project.write_json(_file(), cast)
    return cast


def remove(name):
    name = _clean(name)
    if not name:
        raise ValueError("Say who should leave the cast")
    with project.saving:
        cast = [member for member in members() if not _same(member["name"], name)]
        project.write_json(_file(), cast)
    return cast


def _clean(name):
    return unicodedata.normalize("NFC", _text(name, 100)).strip(JOINERS + " ")


def _fold(text):
    """A text without upper and lower case, sign by sign as in cast.js: Straße is STRASSE, and İpek is ipek."""
    return "".join(sign.lower().upper().lower() for sign in text).replace("\u0307", "")


def _same(one, other):
    return _fold(one) == _fold(other)


def picture_of(member):
    """The ComfyUI name of the picture of a member."""
    try:
        return project.start_picture(member["picture"])
    except ValueError as error:
        raise ValueError(f"The picture of {member['name']} is gone, or it is not a picture. Choose another one under Cast") from error


def _in_word(sign):
    """Whether this sign goes on with a word. The vowel signs of Hindi, for example, are no letters for Python."""
    return sign != "" and (sign in "_" + JOINERS or unicodedata.category(sign)[0] in "LMN")


def _finder(text, cast):
    """A function that returns (end, member) for the name that stands at a place in this text, in any case."""
    signs = [_fold(sign) for sign in text]
    whole, places = "".join(signs), [0, *accumulate(map(len, signs))]
    ends = {place: at for at, place in enumerate(places)}  # STRASSE is longer than Straße
    longest = sorted(((_fold(member["name"]), member) for member in cast), key=lambda one: -len(one[0]))  # "@Mia Wong" is not Mia

    def find(start):
        for name, member in longest:
            end = ends.get(places[start] + len(name))
            if end is not None and whole.startswith(name, places[start]) and not _in_word(text[end:end + 1]):
                return end, member
        return None
    return find


def _mentions(text, cast):
    """(start, end, member) of every @name in a text."""
    find = _finder(text, cast)
    starts = (at for at, sign in enumerate(text) if sign == "@" and not _in_word(text[at - 1:at]))  # not in an e-mail address
    return [(at, *found) for at in starts if (found := find(at + 1))]


def named(cast, *texts):
    """The members that these texts name, each one once, in the order of the texts."""
    return list({member["name"]: member for text in texts for _, _, member in _mentions(unicodedata.normalize("NFC", " ".join(text.split())), cast)}.values())


def known(*texts):
    """The members that these texts name, as they are now."""
    return named(members(), *texts) if any("@" in text for text in texts) else []


def bare(text, cast):
    """A text without the @ in front of the names."""
    whole = unicodedata.normalize("NFC", text)
    found = _mentions(whole, cast)
    for start, end, member in reversed(found):
        whole = whole[:start] + member["name"] + whole[end:]
    return whole if found else text


def _looks(cast):
    return [(member["name"], member["words"].replace("@", "").rstrip(" .")) for member in cast]


def told(text, cast, drawn=()):
    """A prompt as a model gets it: the names without the @, and behind them how each one looks. `drawn`: whose pictures the model sees, in this order."""
    seen, who = [member["name"] for member in drawn], named(cast, text)
    if not who:
        return text
    looks = [f"{name}{f' looks as in image {seen.index(name) + 1}' if name in seen else ''}: {words}." for name, words in _looks(who)]
    text = bare(text, cast).rstrip()
    return " ".join([text if text.endswith((".", "!", "?")) else f"{text}.", *looks])


def tagged(text, cast, own=()):
    """Words of the assistant with an @ in front of the names of these members, where it left it out.
    `own`: what the user has written, the request first. A "robot" in these words need not be @robot, unless only the request says so."""
    if " ".join(text.split()) in {" ".join(one.split()) for one in own}:
        there = named(cast, text)
        cast = [member for member in named(cast, own[0]) if member not in there]
    given, text, made, done = text, unicodedata.normalize("NFC", text), "", 0
    find, longest = _finder(text, cast), sorted((member["name"] for member in cast), key=len, reverse=True)
    names = [name for one in longest for name in (one, one[0].upper() + one[1:])]  # a sentence can begin with it
    for start in range(len(text) if cast else 0):
        before = text[start - 1:start]
        if start < done or _in_word(before):
            continue
        if before == "@":
            sign, end = "", (find(start) or [start])[0]
        else:
            sign, end = "@", next((start + len(name) for name in names if text.startswith(name, start) and not _in_word(text[start + len(name):start + len(name) + 1])), start)
        if end > start:
            made, done = f"{made}{text[done:start]}{sign}{text[start:end]}", end
    return made + text[done:] if made else given


def note(cast):
    """What the assistant has to know about the members that a request names."""
    if not cast:
        return ""
    looks, names = " ".join(f"@{name}: {words}." for name, words in _looks(cast)), ", ".join(f"@{member['name']}" for member in cast)
    return f"\n\nThe cast: {looks} In every prompt they are in, write {names} just like that, with the @, and do not describe how they look: that is added later."
