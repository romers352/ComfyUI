"""Turn a plan into a ComfyUI workflow (API format), using the settings of ComfyUI's own templates."""
import json
import math
import os

from . import cast as people, models
from .plan import plan_timeline

# The negative prompt the Wan models were made with, from ComfyUI's Wan 2.2 template
WAN_NEGATIVE = "色调艳丽，过曝，静态，细节模糊不清，字幕，风格，作品，画作，画面，静止，整体发灰，最差质量，低质量，JPEG压缩残留，丑陋的，残缺的，多余的手指，画得不好的手部，画得不好的脸部，畸形的，毁容的，形态畸形的肢体，手指融合，静止不动的画面，杂乱的背景，三条腿，背景人很多，倒着走，裸露，NSFW"

QUALITIES = {  # the first one is what a new user gets
    "fast": {
        "label": "Fast: Wan 2.2 5B, 720p", "about": "Should fit free Colab (T4, 15 GB). Silent clips. Can start from a picture.", "picture": True,
        "fps": 24, "step": 4, "longest": 5, "sizes": {"landscape": (1280, 704), "portrait": (704, 1280), "square": (960, 960)},
    },
    "strong": {
        "label": "Strong: Wan 2.2 14B, 480p", "about": "A larger model than Fast, but slower. Should fit free Colab (T4, 15 GB). Silent clips.",
        "fps": 16, "step": 4, "longest": 5, "sizes": {"landscape": (832, 480), "portrait": (480, 832), "square": (624, 624)},
    },
    "small": {
        "label": "Small: Wan 2.1 1.3B, 480p", "about": "The smallest download, but the plainest picture and slow. Silent clips.",
        "fps": 16, "step": 4, "longest": 5, "sizes": {"landscape": (832, 480), "portrait": (480, 832), "square": (624, 624)},
    },
    "standard": {
        "label": "Standard: Wan 2.2 5B, 720p", "about": "For 16 GB GPUs and up. Silent clips. Can start from a picture.", "picture": True,
        "fps": 24, "step": 4, "longest": 5, "sizes": {"landscape": (1280, 704), "portrait": (704, 1280), "square": (960, 960)},
    },
    "best": {
        "label": "Best: Wan 2.2 14B, 720p", "about": "For 24 GB GPUs and up. Silent clips.",
        "fps": 16, "step": 4, "longest": 5, "sizes": {"landscape": (1280, 720), "portrait": (720, 1280), "square": (960, 960)},
    },
    "sound": {
        "label": "With sound: LTX-2.5, 720p", "about": "For 24 GB GPUs and up. Clips have sound. Can start from a picture. Needs a Hugging Face token and has its own license.", "picture": True,
        "fps": 24, "step": 8, "still": 8, "longest": 5, "sizes": {"landscape": (1280, 704), "portrait": (704, 1280), "square": (960, 960)},
    },
}

DEFAULT = next(iter(QUALITIES))


class Workflow:
    def __init__(self):
        self.nodes = {}

    def add(self, class_type, title=None, **inputs):
        """Add a node and return its id. Inputs that are (id, output) pairs become links."""
        key = str(len(self.nodes) + 1)
        self.nodes[key] = {
            "class_type": class_type,
            "inputs": {name: list(value) if isinstance(value, tuple) else value for name, value in inputs.items()},
            "_meta": {"title": title or class_type},
        }
        return key


def _names(quality):
    return [os.path.basename(path) for _, _, path in models.QUALITY_FILES[quality]]


def _wan_parts(flow, encoder, vae):
    clip = flow.add("CLIPLoader", "Load text encoder", clip_name=encoder, type="wan", device="default")
    vae = flow.add("VAELoader", "Load VAE", vae_name=vae)
    negative = flow.add("CLIPTextEncode", "Avoid", clip=(clip, 0), text=WAN_NEGATIVE)
    return clip, vae, negative


def _finish(flow, samples, vae, fps, n, tiled=False):
    # In tiles it needs less graphics memory. Each tile has all frames of a shot, because a cut in time can show as a flash.
    decode, more = ("VAEDecodeTiled", {"tile_size": 768, "overlap": 64, "temporal_size": 128, "temporal_overlap": 8}) if tiled else ("VAEDecode", {})
    images = flow.add(decode, f"Shot {n} frames", samples=(samples, 0), vae=(vae, 0), **more)
    return flow.add("CreateVideo", f"Shot {n} video", images=(images, 0), fps=fps)


def _single_wan(flow, quality, size, frames, fps, steps, cfg):
    unet, encoder, vae_name = _names(quality)
    model = flow.add("UNETLoader", "Load video model", unet_name=unet, weight_dtype="default")
    model = flow.add("ModelSamplingSD3", "Shift", model=(model, 0), shift=8.0)
    clip, vae, negative = _wan_parts(flow, encoder, vae_name)

    def shot(n, prompt, seed, picture=None):
        positive = flow.add("CLIPTextEncode", f"Shot {n} prompt", clip=(clip, 0), text=prompt)
        if quality == "small":
            latent = flow.add("EmptyHunyuanLatentVideo", f"Shot {n} size", width=size[0], height=size[1], length=frames, batch_size=1)
        else:
            latent = flow.add("Wan22ImageToVideoLatent", f"Shot {n} size", vae=(vae, 0), width=size[0], height=size[1], length=frames, batch_size=1,
                              **({"start_image": (picture, 0)} if picture else {}))
        samples = flow.add("KSampler", f"Shot {n} generate", model=(model, 0), seed=seed, steps=steps, cfg=cfg, sampler_name="uni_pc", scheduler="simple",
                           positive=(positive, 0), negative=(negative, 0), latent_image=(latent, 0), denoise=1.0)
        return _finish(flow, samples, vae, fps, n)
    return shot


def _small(flow, size, frames, fps):
    return _single_wan(flow, "small", size, frames, fps, 30, 6.0)


def _standard(flow, size, frames, fps):
    return _single_wan(flow, "standard", size, frames, fps, 20, 5.0)


def _fast(flow, size, frames, fps):
    unet, encoder, vae_name, lora = _names("fast")
    model = flow.add("UNETLoader", "Load video model", unet_name=unet, weight_dtype="default")
    model = flow.add("LoraLoaderModelOnly", "3-step", model=(model, 0), lora_name=lora, strength_model=1.0)
    clip = flow.add("CLIPLoader", "Load text encoder", clip_name=encoder, type="wan", device="default")
    vae = flow.add("VAELoader", "Load VAE", vae_name=vae_name)
    sampler = flow.add("KSamplerSelect", "Sampler", sampler_name="lcm")
    steps = flow.add("ManualSigmas", "Steps", sigmas="1.0, 0.757, 0.522, 0.0")  # the three steps FastWan was trained for: others look worse

    def shot(n, prompt, seed, picture=None):
        positive = flow.add("CLIPTextEncode", f"Shot {n} prompt", clip=(clip, 0), text=prompt)
        latent = flow.add("Wan22ImageToVideoLatent", f"Shot {n} size", vae=(vae, 0), width=size[0], height=size[1], length=frames, batch_size=1, **({"start_image": (picture, 0)} if picture else {}))
        guider = flow.add("BasicGuider", f"Shot {n} guide", model=(model, 0), conditioning=(positive, 0))
        noise = flow.add("RandomNoise", f"Shot {n} seed", noise_seed=seed)
        samples = flow.add("SamplerCustomAdvanced", f"Shot {n} generate", noise=(noise, 0), guider=(guider, 0), sampler=(sampler, 0), sigmas=(steps, 0), latent_image=(latent, 0))
        return _finish(flow, samples, vae, fps, n, tiled=True)
    return shot


def _wan_14b(flow, quality, size, frames, fps):
    high, low, high_lora, low_lora, encoder, vae_name = _names(quality)
    stages = []
    for title, unet, lora in (("motion", high, high_lora), ("detail", low, low_lora)):
        model = flow.add("UNETLoader", f"Load {title} model", unet_name=unet, weight_dtype="default")
        model = flow.add("LoraLoaderModelOnly", f"4-step {title}", model=(model, 0), lora_name=lora, strength_model=1.0)
        stages.append(flow.add("ModelSamplingSD3", f"Shift {title}", model=(model, 0), shift=5.0))
    clip, vae, negative = _wan_parts(flow, encoder, vae_name)

    def shot(n, prompt, seed, picture=None):
        positive = flow.add("CLIPTextEncode", f"Shot {n} prompt", clip=(clip, 0), text=prompt)
        samples = flow.add("EmptyHunyuanLatentVideo", f"Shot {n} size", width=size[0], height=size[1], length=frames, batch_size=1)
        for stage, title, start, end, noise in ((stages[0], "motion", 0, 2, "enable"), (stages[1], "detail", 2, 4, "disable")):
            samples = flow.add("KSamplerAdvanced", f"Shot {n} {title}", model=(stage, 0), add_noise=noise, noise_seed=seed if start == 0 else 0, steps=4, cfg=1.0,
                               sampler_name="euler", scheduler="simple", positive=(positive, 0), negative=(negative, 0), latent_image=(samples, 0),
                               start_at_step=start, end_at_step=end, return_with_leftover_noise="enable" if start == 0 else "disable")
        return _finish(flow, samples, vae, fps, n)
    return shot


def _best(flow, size, frames, fps):
    return _wan_14b(flow, "best", size, frames, fps)


def _strong(flow, size, frames, fps):
    return _wan_14b(flow, "strong", size, frames, fps)


def _sound(flow, size, frames, fps):
    unet, encoder, vae_name, audio_vae_name, upscaler = _names("sound")
    model = flow.add("UNETLoader", "Load video model", unet_name=unet, weight_dtype="default")
    clip = flow.add("CLIPLoader", "Load text encoder", clip_name=encoder, type="ltxv", device="default")
    vae = flow.add("VAELoader", "Load video VAE", vae_name=vae_name)
    audio_vae = flow.add("VAELoader", "Load audio VAE", vae_name=audio_vae_name)
    upscale = flow.add("LatentUpscaleModelLoader", "Load upscaler", model_name=upscaler)
    sampler = flow.add("KSamplerSelect", "Sampler", sampler_name="euler_ancestral")
    draft = flow.add("ManualSigmas", "Draft steps", sigmas="1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0")
    refine = flow.add("ManualSigmas", "Refine steps", sigmas="0.85, 0.7250, 0.4219, 0.0")
    negative = flow.add("CLIPTextEncode", "Avoid", clip=(clip, 0), text="blurry, low quality, distorted, watermark, subtitles")

    def shot(n, prompt, seed, picture=None):
        if picture:  # smaller, then a little compressed, like the videos the model has learned from
            picture = flow.add("ResizeImageMaskNode", f"Shot {n} start size", input=(picture, 0), resize_type="scale longer dimension", scale_method="lanczos", **{"resize_type.longer_size": 1536})
            picture = flow.add("LTXVPreprocess", f"Shot {n} start picture", image=(picture, 0), img_compression=18)
        positive = flow.add("CLIPTextEncode", f"Shot {n} prompt", clip=(clip, 0), text=prompt)
        cond = flow.add("LTXVConditioning", f"Shot {n} frame rate", positive=(positive, 0), negative=(negative, 0), frame_rate=float(fps))
        guider = flow.add("LTXVDualCFGGuider", f"Shot {n} guide", model=(model, 0), positive=(cond, 0), negative=(cond, 1), video_cfg=1.0, audio_cfg=1.0)
        video = flow.add("EmptyLTXVLatentVideo", f"Shot {n} size", width=size[0] // 2, height=size[1] // 2, length=frames, batch_size=1)
        audio = flow.add("LTXVEmptyLatentAudio", f"Shot {n} sound", audio_vae=(audio_vae, 0), frames_number=frames, frame_rate=fps, batch_size=1)
        video, audio = (video, 0), (audio, 0)
        for title, sigmas, offset in (("draft", draft, 0), ("refine", refine, 1)):
            if offset:
                video = (flow.add("LTXVLatentUpsampler", f"Shot {n} upscale", samples=video, upscale_model=(upscale, 0), vae=(vae, 0)), 0)
            if picture:
                video = (flow.add("LTXVImgToVideoInplace", f"Shot {n} {title} start", vae=(vae, 0), image=(picture, 0), latent=video, strength=1.0 if offset else 0.7, bypass=False), 0)
            both = flow.add("LTXVConcatAVLatent", f"Shot {n} {title} input", video_latent=video, audio_latent=audio)
            noise = flow.add("RandomNoise", f"Shot {n} {title} seed", noise_seed=seed + offset)
            samples = flow.add("SamplerCustomAdvanced", f"Shot {n} {title}", noise=(noise, 0), guider=(guider, 0), sampler=(sampler, 0), sigmas=(sigmas, 0), latent_image=(both, 0))
            parts = flow.add("LTXVSeparateAVLatent", f"Shot {n} {title} result", av_latent=(samples, 0))
            video, audio = (parts, 0), (parts, 1)
        images = flow.add("VAEDecodeTiled", f"Shot {n} frames", samples=video, vae=(vae, 0), tile_size=512, overlap=64, temporal_size=64, temporal_overlap=16)
        sound = flow.add("LTXVAudioVAEDecode", f"Shot {n} sound out", samples=audio, audio_vae=(audio_vae, 0))
        return flow.add("CreateVideo", f"Shot {n} video", images=(images, 0), audio=(sound, 0), fps=float(fps))
    return shot


def _music(flow, tags, seconds, seed):
    seconds = max(10.0, math.ceil(seconds) + 1.0)
    loader = flow.add("CheckpointLoaderSimple", "Load music model", ckpt_name=os.path.basename(models.MUSIC[2]))
    model = flow.add("ModelSamplingAuraFlow", "Music shift", model=(loader, 0), shift=3.0)
    positive = flow.add("TextEncodeAceStepAudio1.5", "Music prompt", clip=(loader, 1), tags=tags, lyrics="[Instrumental]", seed=seed, bpm=100, duration=seconds,
                        timesignature="4", language="en", keyscale="C major", generate_audio_codes=True, cfg_scale=2.0, temperature=0.85, top_p=0.9, top_k=0, min_p=0.0)
    negative = flow.add("ConditioningZeroOut", "No music prompt", conditioning=(positive, 0))
    latent = flow.add("EmptyAceStep1.5LatentAudio", "Music length", seconds=seconds, batch_size=1)
    samples = flow.add("KSampler", "Generate music", model=(model, 0), seed=seed, steps=8, cfg=1.0, sampler_name="euler", scheduler="simple",
                       positive=(positive, 0), negative=(negative, 0), latent_image=(latent, 0), denoise=1.0)
    return flow.add("VAEDecodeAudio", "Music", samples=(samples, 0), vae=(loader, 2))


BUILDERS = {"fast": _fast, "strong": _strong, "small": _small, "standard": _standard, "best": _best, "sound": _sound}


def _shots(flow, quality, size, seconds):
    """The models of one quality. Returns (function that adds a shot, frames, frames per second)."""
    recipe = QUALITIES[quality]
    # every shot has the same length, and the models only accept lengths of step * n + 1
    frames = (max(1, round(seconds * recipe["fps"] / recipe["step"])) * recipe["step"] if seconds else recipe.get("still", 0)) + 1
    return BUILDERS[quality](flow, size, frames, recipe["fps"]), frames, recipe["fps"]


def check_picture(quality):
    if not QUALITIES[quality].get("picture"):
        able = " or ".join(recipe["label"].split(":")[0] for recipe in QUALITIES.values() if recipe.get("picture"))
        raise ValueError(f"This video model cannot start from a picture. Choose {able}.")


def _picture(flow, quality, name, n=1):
    if not name:
        return None
    check_picture(quality)
    of = f" of shot {n}" if n > 1 else ""
    return flow.add("ImageFromBatch", f"First picture{of}", image=(flow.add("LoadImage", f"Start picture{of}", image=name), 0), batch_index=0, length=1)  # a GIF has many


def pictured(quality, text, cast):
    """The members in a text whose pictures decide how the shot begins."""
    return [member for member in people.named(cast, text) if member["picture"]][:people.REFERENCES] if QUALITIES[quality].get("picture") else []


def _klein(flow, size):
    """FLUX.2 [klein] draws a picture with the cast in it: ComfyUI's template for editing with this model. Returns the function that adds one."""
    unet, encoder, vae_name = [os.path.basename(path) for _, _, path in models.CAST]
    model = flow.add("UNETLoader", "Load picture model", unet_name=unet, weight_dtype="default")
    clip = flow.add("CLIPLoader", "Load its text encoder", clip_name=encoder, type="flux2", device="default")
    vae = flow.add("VAELoader", "Load its VAE", vae_name=vae_name)
    sampler = flow.add("KSamplerSelect", "Picture sampler", sampler_name="euler")
    steps = flow.add("Flux2Scheduler", "Picture steps", steps=4, width=size[0], height=size[1])
    seen = {}

    def reference(member):
        name = member["name"]
        if name not in seen:
            image = flow.add("ImageFromBatch", f"{name}, first picture", image=(flow.add("LoadImage", name, image=people.picture_of(member)), 0), batch_index=0, length=1)  # a GIF has many
            image = flow.add("ImageScaleToTotalPixels", f"{name}, size", image=(image, 0), upscale_method="lanczos", megapixels=1.0, resolution_steps=1)
            seen[name] = flow.add("VAEEncode", f"{name}, for the model", pixels=(image, 0), vae=(vae, 0))
        return seen[name]

    def draw(n, text, cast, seed):
        positive = flow.add("CLIPTextEncode", f"Shot {n} first picture", clip=(clip, 0), text=text)
        negative = flow.add("ConditioningZeroOut", f"Shot {n} avoid nothing", conditioning=(positive, 0))
        for member in cast:
            latent = (reference(member), 0)
            positive, negative = [flow.add("ReferenceLatent", f"Shot {n} with {member['name']}", conditioning=(side, 0), latent=latent) for side in (positive, negative)]
        guider = flow.add("CFGGuider", f"Shot {n} picture guide", model=(model, 0), positive=(positive, 0), negative=(negative, 0), cfg=1.0)
        noise = flow.add("RandomNoise", f"Shot {n} picture seed", noise_seed=seed)
        empty = flow.add("EmptyFlux2LatentImage", f"Shot {n} picture size", width=size[0], height=size[1], batch_size=1)
        samples = flow.add("SamplerCustomAdvanced", f"Shot {n} draw", noise=(noise, 0), guider=(guider, 0), sampler=(sampler, 0), sigmas=(steps, 0), latent_image=(empty, 0))
        return flow.add("VAEDecode", f"Shot {n} picture", samples=(samples, 0), vae=(vae, 0))
    return draw


def _starts(flow, quality, size, cast):
    """A function that adds the picture a shot begins with, if it has one: the user's own, or else one with the members its words name."""
    draw = None

    def start(n, text, seed, picture=None):
        nonlocal draw
        seen = [] if picture else pictured(quality, text, cast)
        if not seen:
            return _picture(flow, quality, picture, n)
        draw = draw or _klein(flow, size)
        return draw(n, people.told(text, cast, seen), seen, seed)
    return start


def build_workflow(plan, quality, shape, music, seed, voice=None, beat=False, subtitles=False, picture=None, cast=()):
    """The complete workflow: every shot, the music, the voice, and the timeline that joins them. A shot can begin with a picture: the first one with `picture`, each with its own."""
    size = QUALITIES[quality]["sizes"][shape]
    flow = Workflow()
    start, seeds = _starts(flow, quality, size, cast), [seed + i * 10 for i in range(len(plan["shots"]))]
    pictures = [start(n, item["prompt"], seeds[n - 1], item.get("picture") or (picture if n == 1 else None)) for n, item in enumerate(plan["shots"], 1)]
    shot, frames, fps = _shots(flow, quality, size, plan["shots"][0]["seconds"])
    media = {}

    def save(output, name, title):
        media[f"media.media{len(media)}"] = (flow.add("VideoStudioSave", title, media=(output, 0), name=name), 0)
        return f"${len(media) - 1}"

    for i, item in enumerate(plan["shots"], 1):
        save(shot(i, people.told(item["prompt"], cast), seeds[i - 1], pictures[i - 1]), f"shot_{i:02}", f"Save shot {i}")
    count = len(plan["shots"])
    lines = [i for i, item in enumerate(plan["shots"]) if voice and item["voice"]]
    first_line = count + bool(music)
    timeline = plan_timeline(plan, size, fps, [frames / fps] * count, f"${count}" if music else None, quality=quality,
                             voices=[(i, f"${first_line + n}") for n, i in enumerate(lines)], beat=beat, subtitles=subtitles)
    if music:
        save(_music(flow, plan["music"], timeline["audio"][0]["out"], seed), "music", "Save music")
    for i in lines:
        save(flow.add("VideoStudioSpeak", f"Voice {i + 1}", text=plan["shots"][i]["voice"], voice=voice), f"voice_{i + 1:02}", f"Save voice {i + 1}")
    flow.add("VideoStudioTimeline", "Video Studio timeline", timeline=json.dumps(timeline), name="video", **media)
    return flow.nodes


# ---------- single jobs for the editor ----------

def nearest_shape(quality, width, height):
    """The size this quality can make that looks most like the project."""
    return min(QUALITIES[quality]["sizes"].values(), key=lambda size: abs(math.log(size[0] / size[1] * height / width)))


def _save(flow, output, name):
    """Save one file as the only result."""
    saved = flow.add("VideoStudioSave", f"Save {name}", media=(output, 0), name=name)
    flow.add("PreviewAny", "Result", source=(saved, 0))
    return flow.nodes


def shot_workflow(prompt, quality, width, height, seconds, seed, picture=None, cast=()):
    flow, size = Workflow(), nearest_shape(quality, width, height)
    first = _starts(flow, quality, size, cast)(1, prompt, seed, picture)
    shot, _, _ = _shots(flow, quality, size, seconds)
    return _save(flow, shot(1, people.told(prompt, cast), seed, first), "shot")


def picture_workflow(prompt, quality, width, height, seed, cast=()):
    """One picture of a shot. With pictures of the cast it is the one the shot will begin with. Else the model that will make the video draws it: the shortest video it can make, without the step that joins the pictures."""
    flow, size = Workflow(), nearest_shape(quality, width, height)
    if first := _starts(flow, quality, size, cast)(1, prompt, seed):
        return _save(flow, first, "drawing")
    shot, _, _ = _shots(flow, quality, size, 0)
    images = flow.nodes.pop(shot(1, people.told(prompt, cast), seed))["inputs"]["images"][0]
    return _save(flow, images, "drawing")


def music_workflow(prompt, seconds, seed):
    flow = Workflow()
    return _save(flow, _music(flow, prompt, seconds, seed), "music")


def voice_workflow(text, person):
    flow = Workflow()
    return _save(flow, flow.add("VideoStudioSpeak", "Voice", text=text, voice=person), "voice")


def node_workflow(class_type, **inputs):
    flow = Workflow()
    flow.add(class_type, **inputs)
    return flow.nodes
