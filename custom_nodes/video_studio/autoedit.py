"""Finish an edit once its files exist: shots change on the beat, the narrator speaks over the right shot, subtitles follow the voice."""
import textwrap

import numpy as np

from . import render, timeline as tl

RATE = 100  # looks at the sound this many times a second
PAUSE = 0.15  # seconds between two sentences


def find_beats(samples, rate):
    """Times of the beats in mono samples, in seconds. Empty for silence and even tones (Ellis, 2007)."""
    from scipy.signal import stft
    if len(samples) < rate * 2 or np.abs(samples).max(initial=0) < 1e-3:
        return []
    hop = rate // RATE
    size = hop * 4
    _, _, spectrum = stft(samples, rate, nperseg=size, noverlap=size - hop, padded=False)
    loud = np.log1p(1000 * np.abs(spectrum))
    onsets = np.maximum(0, np.diff(loud, axis=1, prepend=loud[:, :1])).mean(0)
    onsets = np.maximum(0, onsets - np.convolve(onsets, np.ones(RATE) / RATE, "same"))
    if onsets.std() < 1e-4:
        return []
    onsets /= onsets.std()
    # the step that repeats best, preferring speeds near 120 beats a minute
    steps = np.arange(RATE * 60 // 200, min(RATE * 60 // 50, len(onsets) // 2) + 1)
    alike = np.array([np.dot(onsets[step:], onsets[:-step]) / (len(onsets) - step) for step in steps])
    best = int(np.argmax(alike * np.exp(-0.5 * np.log2(steps / (RATE * 0.5)) ** 2)))
    if alike.max() < 0.1:
        return []
    half = steps[best] // 2 - steps[0]  # fast music: the points in between are beats too
    if half >= 0:
        near = alike[max(0, half - 1):half + 2]
        if near.max() > 0.9 * alike[best]:
            best = max(0, half - 1) + int(np.argmax(near))
    step = int(steps[best])
    # the best chain of beats that keeps this step
    score, before = onsets.copy(), np.full(len(onsets), -1)
    gaps = np.arange(step // 2, step * 2 + 1)
    cost = -100 * np.log(gaps / step) ** 2
    for i in range(gaps[0], len(onsets)):
        usable = gaps <= i
        options = score[i - gaps[usable]] + cost[usable]
        best = int(np.argmax(options))
        if options[best] > 0:
            score[i] += options[best]
            before[i] = i - gaps[usable][best]
    at, beats = len(score) - step + int(np.argmax(score[-step:])), []
    while at >= 0:
        beats.append(at / RATE)
        at = before[at]
    return beats[::-1]


def cut_lengths(lengths, overlaps, beats, shortest, fps=None):
    """New lengths, never longer, so that every change lands on a beat. With fps they are whole pictures.

    overlaps[i] is what shot i shares with the one before it (below 0: the free time between them). A change is in the middle of what they share.
    A shot keeps its length when no beat fits.
    """
    result, start = [], 0.0
    for i, length in enumerate(lengths):
        shared = overlaps[i + 1] if i + 1 < len(lengths) else 0
        if i + 1 < len(lengths):
            half = max(0, shared) / 2
            least = max(min(shortest[i], length), max(0, overlaps[i]) + 2 * half, 0.1)
            fitting = [beat + half - start for beat in beats if least <= beat + half - start <= length + 1e-6]
            if fitting:  # rounded here, so the next shot is fitted from where this one really ends
                length = min(max(fitting) if fps is None else round(max(fitting) * fps) / fps, length)
        result.append(length)
        start += length - shared
    return result


def music_beats(path, start, begin, length):
    """Beats of a sound file placed at `start` in the video, in seconds of the video."""
    samples = render.read_audio(path, begin, begin + min(length, 600))
    return [] if samples is None else [start + beat for beat in find_beats(samples.mean(0), render.SAMPLE_RATE)]


def subtitles(text, start, length, width=42):
    """The text of one voice line in short pieces, each shown about as long as it takes to say."""
    pieces = textwrap.wrap(text, width)
    if not pieces:
        return []
    letters, at, made = sum(map(len, pieces)), start, []
    while len(pieces) > 1 and length * min(map(len, pieces)) / letters < 0.05:  # a flash nobody can read
        width *= 2
        pieces = textwrap.wrap(text, width)
        letters = sum(map(len, pieces))
    for piece in pieces:
        shown = length * len(piece) / letters
        made.append({"text": piece, "start": round(at, 3), "duration": max(0.05, round(shown, 3)), "size": 6, "y": 0.9})
        at += shown
    return made


def place_voices(lines, total):
    """Start times for voice lines given as (wanted start, length): in order, without overlap, and inside the video if they fit."""
    pause = min(PAUSE, max(0, total - sum(length for _, length in lines)) / max(1, len(lines) - 1))
    starts, free, limit = [], 0, total
    for wanted, length in lines:
        starts.append(max(wanted, free))
        free = starts[-1] + length + pause
    for i in reversed(range(len(starts))):
        starts[i] = min(starts[i], limit - lines[i][1])
        limit = starts[i] - pause
    free = 0
    for i, (_, length) in enumerate(lines):  # lines that do not fit run past the end, one after the other
        starts[i] = max(starts[i], free)
        free = starts[i] + length
    return starts


def finish(timeline, resolve):
    """Turn the open wishes of a planned timeline into fixed times. Returns a new timeline without wishes."""
    timeline = render.trim_to_media(tl.normalize(timeline), resolve)
    fps, clips = timeline["fps"], timeline["clips"]
    voices = [item for item in timeline["audio"] if item["shot"] is not None and item["shot"] < len(clips)]
    music = [item for item in timeline["audio"] if not item["voice"]]
    spans, before = tl.layout(timeline)
    if timeline["beat"] and music:
        beats = music_beats(resolve(music[0]["src"]), music[0]["start"], music[0]["in"], music[0]["out"] - music[0]["in"])
        spoken = {item["shot"]: item["out"] - item["in"] + 2 * PAUSE for item in voices}
        lengths = cut_lengths([span["frames"] / fps for span in spans], [span["overlap"] / fps for span in spans], beats, [max(1, spoken.get(i, 0)) for i in range(len(clips))], fps)
        for clip, length in zip(clips, lengths):
            clip["out"] = min(clip["out"], clip["in"] + length)
        spans, _ = tl.layout(timeline)
    total = spans[-1]["start"] + spans[-1]["frames"]
    for item in music:
        if abs(item["start"] + item["out"] - item["in"] - before / fps) < 0.5:  # music that ended with the video still does
            item["out"] = min(item["out"], item["in"] + max(0.05, total / fps - item["start"]))
    for title in timeline["titles"]:
        if title["shot"] is not None and title["shot"] < len(spans):
            span = spans[title["shot"]]
            title |= {"start": span["start"] / fps, "duration": span["frames"] / fps, "keyframes": tl.animate("fade in and out", span["frames"] / fps)}
            if timeline["subtitles"] and voices:
                title["y"] = 0.15  # subtitles need the lower part
    lengths = [item["out"] - item["in"] for item in voices]
    for item, start, length in zip(voices, place_voices([(spans[item["shot"]]["start"] / fps + PAUSE, length) for item, length in zip(voices, lengths)], total / fps), lengths):
        item["start"] = start
        if timeline["subtitles"]:
            timeline["titles"] += subtitles(item["voice"], start, length)
    for item in timeline["titles"] + timeline["audio"]:
        item["shot"] = None
    return tl.normalize(timeline | {"beat": False, "subtitles": False})
