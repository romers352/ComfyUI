"""Take steady background noise, such as hiss, hum and wind, out of a sound file."""
import os
import uuid

import av
import numpy as np
import torch

from .render import start_of

LEVELS = {"light": (8, 1.5), "medium": (16, 2), "strong": (30, 3)}  # how many dB the noise goes down, and how much above it still counts as noise
WINDOW, HOP = 2048, 512
BLOCK = 2048 * HOP  # samples worked on at a time, so that hours of sound fit into memory
MARGIN = 2 * WINDOW  # what a sample needs to know about the sound around it
FRAMES = 4000  # parts of the sound that the noise is measured on


def _blocks(path):
    """The sound from where a player starts the file, in pieces of BLOCK samples for every channel."""
    with av.open(path) as container:
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="fltp", layout=stream.layout, rate=stream.rate)
        waiting, skip = [], None
        for frame in container.decode(stream):
            if skip is None:
                begin = round(((frame.time or 0) - start_of(container)) * stream.rate)
                skip = max(0, -begin)
                waiting = [np.zeros((stream.channels, max(0, begin)), np.float32)]
            for part in resampler.resample(frame):
                samples = part.to_ndarray()
                waiting.append(samples[:, skip:])
                skip = max(0, skip - samples.shape[1])
            if sum(samples.shape[1] for samples in waiting) >= BLOCK:
                whole = np.concatenate(waiting, 1)
                while whole.shape[1] >= BLOCK:
                    yield torch.from_numpy(whole[:, :BLOCK].copy())
                    whole = whole[:, BLOCK:]
                waiting = [whole]
        waiting += [part.to_ndarray() for part in resampler.resample(None)]
        if sum(samples.shape[1] for samples in waiting):
            yield torch.from_numpy(np.concatenate(waiting, 1))


def _spectrum(samples):
    """The sound as frequencies over time, and how loud each of them is, evened out over a tenth of a second."""
    found = torch.stft(samples, WINDOW, HOP, window=torch.hann_window(WINDOW), pad_mode="constant", return_complex=True)
    return found, torch.nn.functional.avg_pool1d(found.abs() ** 2, 9, 1, 4, count_include_pad=False)


def _noise(path):
    """How loud each frequency is in the quiet parts, for every channel. None if there is only silence.

    Silence before and after the sound does not count, but in its pauses it does: then there is no noise."""
    kept, step = [], 1
    for block in _blocks(path):
        kept.append(_spectrum(block)[1][..., ::step])
        if sum(part.shape[-1] for part in kept) > FRAMES:
            kept, step = [torch.cat(kept, -1)[..., ::2]], step * 2
    found = torch.cat(kept, -1) if kept else torch.zeros(1, 1, 0)
    heard = (found.mean((0, 1)) > 1e-9).nonzero()
    if not len(heard):
        return None
    found = found[..., int(heard[0]):int(heard[-1]) + 1]
    return found.sort(-1).values[..., found.shape[-1] * 15 // 100, None] * 1.4


def clean(path, amount, target):
    """Write a copy of the sound with less noise as FLAC. It is as long as the original and has the same channels."""
    depth, over = LEVELS[amount]
    with av.open(path) as container:
        if not container.streams.audio:
            raise ValueError("This file has no sound")
        layout, rate = container.streams.audio[0].layout.name, container.streams.audio[0].rate
    noise = _noise(path)

    def cleaned():
        before, blocks = None, _blocks(path)
        block = next(blocks, None)
        while block is not None:
            after = next(blocks, None)
            around = [part for part in (before, block, None if after is None else after[:, :MARGIN]) if part is not None]
            samples = torch.cat(around, 1)
            if noise is not None:
                found, loud = _spectrum(samples)
                gain = (1 - over * noise / loud.clamp_min(1e-12)).clamp_min(0).sqrt().clamp_min(10 ** (-depth / 20))
                samples = torch.istft(found * gain, WINDOW, HOP, window=torch.hann_window(WINDOW), length=samples.shape[1])
            start = 0 if before is None else MARGIN
            yield samples[:, start:start + block.shape[1]]
            before, block = block[:, -MARGIN:], after

    os.makedirs(os.path.dirname(target), exist_ok=True)
    waiting = f"{target}.{uuid.uuid4().hex}.part"
    try:
        with av.open(waiting, "w", format="flac") as output:
            stream = output.add_stream("flac", rate=rate, layout=layout)
            count = 0
            for samples in cleaned():
                frame = av.AudioFrame.from_ndarray((samples.clamp(-1, 1).T.contiguous().numpy() * 32767).round().astype(np.int16).reshape(1, -1), format="s16", layout=layout)
                frame.sample_rate, frame.pts = rate, count
                count += samples.shape[1]
                output.mux(stream.encode(frame))
            if not count:
                raise ValueError("This file has no sound")
            output.mux(stream.encode(None))
        os.replace(waiting, target)
    finally:
        if os.path.exists(waiting):
            os.remove(waiting)
