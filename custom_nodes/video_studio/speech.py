"""Voice-over and subtitles with small open models: Phonon speaks English, Whisper writes down what is said."""
import re

import numpy as np
import torch
import transformers
from scipy.signal import resample_poly

import comfy.model_management

from . import models
from .render import read_audio, SAMPLE_RATE

RATE = 16000  # what Whisper listens to
ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
SIGNS = {"°C": " degrees Celsius", "°F": " degrees Fahrenheit", "°": " degrees", "%": " percent", "&": " and ", "+": " plus ", "=": " equals ", "@": " at "}
MONEY = {"$": "dollars", "€": "euros", "£": "pounds", "¥": "yen"}
ORDINALS = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}
NUMBER = r"(?:\d{1,3}(?:,\d{3})+(?!\d)|\d+)(?:\.\d+)?"


def _number(value):
    if value < 20:
        return ONES[value]
    if value < 100:
        return TENS[value // 10 - 2] + (f"-{ONES[value % 10]}" if value % 10 else "")
    for size, name in ((10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand"), (100, "hundred")):
        if value >= size:
            return f"{_number(value // size)} {name}" + (f" {_number(value % size)}" if value % size else "")


def _read(text, year=True):
    """A number the way it is written, such as 1,234 or 2.5, as words."""
    written, _, digits = text.partition(".")
    whole = written.replace(",", "")
    if len(whole) > 12:
        words = " ".join(ONES[int(digit)] for digit in whole)
    elif year and not digits and re.fullmatch(r"(1[1-9]|20)\d\d", written) and int(whole) % 100 > 9:
        words = f"{_number(int(whole[:2]))} {_number(int(whole[2:]))}"
    else:
        words = _number(int(whole))
    return words + (f" point {' '.join(ONES[int(digit)] for digit in digits)}" if digits else "")


SCALES = {"k": "thousand", "m": "million", "b": "billion", "bn": "billion", "t": "trillion"}


def _money(match):
    amount, scale, sign = match["amount"] or match["number"], (match["scale"] or "").strip(), match["sign"] or match["behind"]
    name, scale = MONEY[sign], scale and f" {SCALES.get(scale.lower(), scale.lower())}"
    return f"{_read(amount, False)}{scale} {name.removesuffix('s') if amount == '1' and not scale else name}"


def _ordinal(match):
    return re.sub(r"\w+$", lambda last: ORDINALS.get(last[0]) or (last[0][:-1] + "ie" if last[0].endswith("y") else last[0]) + "th", _read(match[1], False))


def _decade(match):
    words = f"{_number(int(match[1][:2]))} hundred" if re.fullmatch(r"1\d00", match[1]) else _read(match[1])
    return words[:-1] + "ies" if words.endswith("y") else words + "s"


def spoken(text):
    """Numbers and signs as words, which the voice needs."""
    text = re.sub(r"(?<![\w.,)%])[-\u2212](?=[$€£¥]?\d)", "minus ", text)
    text = re.sub(r"(?<=[^\W\d_])(?=[$€£¥]\d)", " ", text)  # US$5
    text = re.sub(rf"(?P<sign>[$€£¥])\s?(?P<amount>{NUMBER})(?P<scale>\s(?i:thousand|million|billion|trillion)\b|(?:bn|[kKmMbBT])\b)?|(?P<number>{NUMBER})\s?(?P<behind>[$€£¥])", _money, text)
    text = re.sub(rf"({NUMBER})(?:st|nd|rd|th)\b", _ordinal, text)
    text = re.sub(r"\b(\d\d\d0|[2-9]0)s\b", _decade, text)
    text = re.sub(r"(?<=\d)(?=[^\W\d_])|(?<=[^\W\d_])(?=\d)", " ", text)  # 3D, MP4
    text = re.sub(NUMBER, lambda match: _read(match[0]), text)
    for sign, word in SIGNS.items():
        text = text.replace(sign, word)
    return " ".join(text.split())


def _load(loader, repo, **options):
    try:
        return loader.from_pretrained(repo, cache_dir=models.cache_folder(), local_files_only=True, **options)
    except OSError as error:
        raise ValueError("The model for this is not downloaded yet, or not complete. Download it on the AI page of the editor.") from error


def speak(text, person):
    """The text as speech: (mono samples, sample rate)."""
    from huggingface_hub import hf_hub_download
    from safetensors.torch import load_file
    kind = getattr(transformers, "GradiumPhononTTSForConditionalGeneration", None)
    if kind is None:
        raise ValueError("The voice needs a newer version of the transformers package (5.21 or later). Update it and restart ComfyUI.")
    text = spoken(text)
    if not re.search(r"\w", text):
        raise ValueError("Write what the voice should say")
    device = comfy.model_management.get_torch_device()
    comfy.model_management.free_memory(1024 ** 3, device)
    processor = _load(transformers.AutoProcessor, models.VOICE)
    model = _load(kind, models.VOICE, dtype=torch.float32).to(device).eval()
    path = hf_hub_download(models.VOICE_PEOPLE, models.person(person), cache_dir=models.cache_folder(), local_files_only=True)
    voice = load_file(path)["speaker_wavs"][0].T.float()
    waves = []
    try:
        for part in processor.split_text(text):  # one at a time, so a long text can be stopped
            comfy.model_management.throw_exception_if_processing_interrupted()
            chat = [[{"role": "user", "content": [{"type": "audio"}, {"type": "text", "text": part}]}]]
            inputs = processor.apply_chat_template(chat, tokenize=True, return_dict=True, add_generation_prompt=True, processor_kwargs={"audio_prompt_latents": [voice]}).to(device)
            with torch.inference_mode():
                made = model.generate(**inputs)
                waves += processor.decode(made.audio_latents, made.audio_latents_mask)
    finally:
        del model
        comfy.model_management.soft_empty_cache()
    return torch.cat([wave.float().cpu().flatten() for wave in waves]), 24000


def transcribe(path, start, seconds, size="small", language=None):
    """The words said in part of a file: {"language", "words": [[word, start, end]]}, in seconds of the file."""
    samples = read_audio(path, start, start + seconds)
    if samples is None:
        raise ValueError("This clip has no sound")
    samples = resample_poly(samples.mean(0), RATE, SAMPLE_RATE).astype(np.float32)
    pieces = [(at, piece) for at, piece in quiet_pieces(samples) if np.abs(piece).max(initial=0) >= 1e-3]  # Whisper invents words for silence
    if not pieces:
        return {"language": language or "en", "words": []}
    device, repo = comfy.model_management.get_torch_device(), models.WHISPER[size]
    dtype = torch.float32 if comfy.model_management.is_device_cpu(device) else torch.float16
    comfy.model_management.free_memory((6 if size == "large" else 3) * 1024 ** 3, device)
    processor = _load(transformers.AutoProcessor, repo)
    model = _load(transformers.WhisperForConditionalGeneration, repo, dtype=dtype).to(device).eval()
    words = []
    try:
        if not language:
            features = processor.feature_extractor(pieces[0][1], sampling_rate=RATE, return_tensors="pt").input_features.to(device, dtype)
            language = processor.tokenizer.decode(model.detect_language(input_features=features))[2:-2]
        listen = transformers.pipeline("automatic-speech-recognition", model=model, tokenizer=processor.tokenizer, feature_extractor=processor.feature_extractor, dtype=dtype, device=device)
        for at, piece in pieces:  # Whisper keeps a lot of memory for each piece until its call ends, so one call each
            comfy.model_management.throw_exception_if_processing_interrupted()
            found = listen({"raw": piece, "sampling_rate": RATE}, return_timestamps="word", generate_kwargs={"task": "transcribe", "language": language})
            words += clean_words(found["chunks"], start + at / RATE, len(piece) / RATE)
    finally:
        del model
        comfy.model_management.soft_empty_cache()
    return {"language": language, "words": words}


def quiet_pieces(samples, longest=30, search=10):
    """(position, samples) of pieces of at most `longest` seconds, cut at the quietest place in the last `search` seconds, so no word is split."""
    at, step = 0, RATE // 10
    while len(samples) - at > longest * RATE:
        begin = at + (longest - search) * RATE
        loud = np.abs(samples[begin:begin + search * RATE]).reshape(-1, step).mean(1)
        cut = begin + (int(np.argmin(np.convolve(loud, np.ones(3), "valid"))) + 1) * step + step // 2
        yield at, samples[at:cut]
        at = cut
    yield at, samples[at:]


def clean_words(chunks, start, seconds):
    """Words in order, inside the clip, each with an end."""
    words, last = [], 0.0
    for chunk in chunks:
        text = chunk["text"].strip()[:80]
        begin, end = chunk["timestamp"]
        if not text or begin is None:
            continue
        begin = min(max(float(begin), last), seconds)
        end = min(max(float(end if end is not None else begin + 0.4), begin + 0.02), seconds)
        if end <= begin:
            continue
        words.append([text, round(start + begin, 3), round(start + end, 3)])
        last = begin
    return words
