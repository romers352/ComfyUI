"""The open models Video Studio uses, and their download. Nothing outside this list can be downloaded."""
import argparse
import os
import shutil
import sys

# Every file is (folder in models/, Hugging Face repo, path in the repo). Folder None: kept in CACHE the way transformers wants it.
CACHE = "video_studio"
WAN21 = "Comfy-Org/Wan_2.1_ComfyUI_repackaged"
WAN22 = "Comfy-Org/Wan_2.2_ComfyUI_Repackaged"
LTX = "Lightricks/LTX-2.5"
WAN22_W4A8 = "PotatoForge/Wan2.2-T2V-A14B-W4A8"

UMT5 = ("text_encoders", WAN21, "split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors")
WAN21_VAE = ("vae", WAN21, "split_files/vae/wan_2.1_vae.safetensors")
WAN22_VAE = ("vae", WAN22, "split_files/vae/wan2.2_vae.safetensors")
WAN22_14B_END = [  # for four steps instead of 20
    ("loras", WAN22, "split_files/loras/wan2.2_t2v_lightx2v_4steps_lora_v1.1_high_noise.safetensors"),
    ("loras", WAN22, "split_files/loras/wan2.2_t2v_lightx2v_4steps_lora_v1.1_low_noise.safetensors"), UMT5, WAN21_VAE,
]
BRAIN_SMALL = ("text_encoders", "Comfy-Org/gemma-4", "text_encoders/gemma4_e2b_it_int8_convrot.safetensors")
BRAIN_LARGE = ("text_encoders", "Comfy-Org/gemma-4", "text_encoders/gemma4_e4b_it_int8_convrot.safetensors")
MUSIC = ("checkpoints", "Comfy-Org/ACE-Step-1.5", "checkpoints/ace_step_1.5_turbo_aio.safetensors")
CAST = [  # FLUX.2 [klein] 4B, all Apache-2.0
    ("diffusion_models", "black-forest-labs/FLUX.2-klein-4b-fp8", "flux-2-klein-4b-fp8.safetensors"),
    ("text_encoders", "Comfy-Org/z_image_turbo", "split_files/text_encoders/qwen_3_4b.safetensors"),
    ("vae", "Comfy-Org/flux2-dev", "split_files/vae/flux2-vae.safetensors"),
]

QUALITY_FILES = {
    "fast": [  # half the size of "standard": free Colab has only 12.7 GB memory
        ("diffusion_models", "Kijai/WanVideo_comfy_fp8_scaled", "TI2V/Wan2_2-TI2V-5B_fp8_e4m3fn_scaled_KJ.safetensors"), UMT5, WAN22_VAE,
        ("loras", "Kijai/WanVideo_comfy", "FastWan/Wan2_2_5B_FastWanFullAttn_lora_rank_128_bf16.safetensors"),
    ],
    "strong": [  # the same model as "best" with smaller numbers, so that it can fit in 15 GB
        ("diffusion_models", WAN22_W4A8, "wan2.2_t2v_high_noise_14B_w4a8.safetensors"),
        ("diffusion_models", WAN22_W4A8, "wan2.2_t2v_low_noise_14B_w4a8.safetensors"), *WAN22_14B_END,
    ],
    "small": [
        ("diffusion_models", WAN21, "split_files/diffusion_models/wan2.1_t2v_1.3B_fp16.safetensors"), UMT5, WAN21_VAE,
    ],
    "standard": [("diffusion_models", WAN22, "split_files/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors"), UMT5, WAN22_VAE],
    "best": [
        ("diffusion_models", WAN22, "split_files/diffusion_models/wan2.2_t2v_high_noise_14B_fp8_scaled.safetensors"),
        ("diffusion_models", WAN22, "split_files/diffusion_models/wan2.2_t2v_low_noise_14B_fp8_scaled.safetensors"), *WAN22_14B_END,
    ],
    "sound": [
        ("diffusion_models", LTX, "diffusion_models/ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors"),
        ("text_encoders", LTX, "text_encoders/gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors"),
        ("vae", LTX, "vae/ltx-2.5-video-vae-bf16.safetensors"),
        ("vae", LTX, "vae/ltx-2.5-audio-vae-bf16.safetensors"),
        ("latent_upscale_models", LTX, "latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors"),
    ],
}

FREE_COLAB = ("fast", "strong", "small")  # chosen for 15 GB graphics memory and 12.7 GB memory

VOICE = "gradium/phonon-31m-en"
VOICE_CODEC = "gradium/phonon-mimi"
VOICE_PEOPLE = "gradium/phonon-voices"
PEOPLE = {
    "Zoey": "NbpkqMVS3CJeq2j8", "Harper": "4SZHfMpw-p46Ywgs", "Everly": "vjFyp2BcCyTlUmYb", "Easton": "LMDIYE0Oa377Qh6Z", "Miles": "d9XCyhjo4JhkHF1d",
    "Preston": "qIxlZ7Ei8KvWlyQH", "Sterling": "6MFfc37kq0sBjBjy", "Maeve (British)": "6PWnV0Nq4wu7RVBT", "Bryony (British)": "gfP44RlHwr2kEwk7", "Hugh (British)": "YyKcxPG7iIgS3jsK",
}
WHISPER = {"small": "openai/whisper-small", "large": "openai/whisper-large-v3-turbo"}
WHISPER_FILES = ["added_tokens.json", "config.json", "generation_config.json", "merges.txt", "model.safetensors", "normalizer.json", "preprocessor_config.json", "special_tokens_map.json",
                 "tokenizer.json", "tokenizer_config.json", "vocab.json"]


def person(name):
    return f"voices/{PEOPLE[name]}.safetensors"


TOOL_FILES = {
    "assistant": [BRAIN_SMALL],
    "assistant_small": [BRAIN_SMALL],
    "assistant_large": [BRAIN_LARGE],
    "music": [MUSIC],
    "cast": CAST,
    "voice": [
        *((None, VOICE, name) for name in ("chat_template.jinja", "config.json", "generation_config.json", "model.safetensors", "processor_config.json", "tokenizer.json", "tokenizer.5.0.0.json", "tokenizer.model", "tokenizer_config.json")),
        *((None, VOICE_CODEC, name) for name in ("config.json", "model.safetensors")),
        *((None, VOICE_PEOPLE, person(name)) for name in PEOPLE),
    ],
    "subtitles": [(None, WHISPER["small"], name) for name in WHISPER_FILES],
    "subtitles_large": [(None, WHISPER["large"], name) for name in WHISPER_FILES],
    "upscale": [("upscale_models", "Comfy-Org/Real-ESRGAN", "RealESRGAN_x4plus.safetensors")],
    "smooth": [("frame_interpolation", "Comfy-Org/Frame-Interpolation", "frame_interpolation/rife_v4.26.safetensors")],
    "cutout": [("background_removal", "Comfy-Org/BiRefNet", "background_removal/birefnet.safetensors")],
}


GB = {  # of the large files; the others are small
    "wan2.1_t2v_1.3B_fp16.safetensors": 2.84, "umt5_xxl_fp8_e4m3fn_scaled.safetensors": 6.74, "wan_2.1_vae.safetensors": 0.25,
    "wan2.2_ti2v_5B_fp16.safetensors": 10, "wan2.2_vae.safetensors": 1.41, "Wan2_2-TI2V-5B_fp8_e4m3fn_scaled_KJ.safetensors": 5.28,
    "Wan2_2_5B_FastWanFullAttn_lora_rank_128_bf16.safetensors": 0.66,
    "wan2.2_t2v_high_noise_14B_w4a8.safetensors": 8.39, "wan2.2_t2v_low_noise_14B_w4a8.safetensors": 8.39,
    "wan2.2_t2v_high_noise_14B_fp8_scaled.safetensors": 14.29, "wan2.2_t2v_low_noise_14B_fp8_scaled.safetensors": 14.29,
    "wan2.2_t2v_lightx2v_4steps_lora_v1.1_high_noise.safetensors": 1.23, "wan2.2_t2v_lightx2v_4steps_lora_v1.1_low_noise.safetensors": 1.23,
    "ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors": 21.5, "gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors": 15.37,
    "ltx-2.5-video-vae-bf16.safetensors": 1.47, "ltx-2.5-audio-vae-bf16.safetensors": 0.36, "ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors": 1,
    "gemma4_e2b_it_int8_convrot.safetensors": 5.2, "gemma4_e4b_it_int8_convrot.safetensors": 8.09, "ace_step_1.5_turbo_aio.safetensors": 10.03,
    "flux-2-klein-4b-fp8.safetensors": 4.07, "qwen_3_4b.safetensors": 8.045, "flux2-vae.safetensors": 0.34,
    "RealESRGAN_x4plus.safetensors": 0.07, "rife_v4.26.safetensors": 0.02, "birefnet.safetensors": 0.44,
    WHISPER["small"]: 0.97, WHISPER["large"]: 1.62, VOICE: 0.1, VOICE_CODEC: 0.04,
}


def files_for(what, music=True):
    """Files for a quality (with the assistant, and music if wanted) or for one tool."""
    if what == "assistant" and installed(BRAIN_LARGE[0], BRAIN_LARGE[2]):
        return [BRAIN_LARGE]  # either one will do
    if what in TOOL_FILES:
        return TOOL_FILES[what]
    brain = BRAIN_SMALL if what in FREE_COLAB and not installed(BRAIN_LARGE[0], BRAIN_LARGE[2]) else BRAIN_LARGE
    return [*QUALITY_FILES[what], brain, *([MUSIC] if music else [])]


def cache_folder():
    import folder_paths
    return os.path.join(folder_paths.models_dir, CACHE)


def installed(folder, path, repo=None):
    import folder_paths
    if folder is None:
        from huggingface_hub import try_to_load_from_cache
        return isinstance(try_to_load_from_cache(repo, path, cache_dir=cache_folder()), str)
    return folder_paths.get_full_path(folder, os.path.basename(path)) is not None


def status(what, music=True):
    return [{"name": os.path.basename(path), "repo": repo, "installed": installed(folder, path, repo)} for folder, repo, path in files_for(what, music)]


def missing(what, music=False):
    return [entry for entry in files_for(what, music) if not installed(entry[0], entry[2], entry[1])]


class Needed(ValueError):
    """Model files that the user has to download first. `lack` is what a page needs to offer that, and `needs` in it what the page sends to "download"."""

    def __init__(self, files, text="", **needs):
        files = {(os.path.basename(path), repo) for _, repo, path in files}
        size = sum(GB.get(repo if name == "model.safetensors" else name, 0) for name, repo in files)
        self.lack = {"missing": sorted(name for name, _ in files), "size": f"{size:.1f} GB" if size >= 1 else f"{size * 1000:.0f} MB" if size else "", "needs": needs}
        super().__init__(text or f"This needs {f'{len(files)} model files that are' if len(files) > 1 else 'a model that is'} not downloaded yet.")


def download(what, music=True, on_file=lambda name, index, count: None):
    import folder_paths
    from huggingface_hub import hf_hub_download
    wanted = missing(what, music)
    for i, (folder, repo, path) in enumerate(wanted, 1):
        name = os.path.basename(path)
        on_file(name, i, len(wanted))
        if folder is None:
            hf_hub_download(repo, path, cache_dir=cache_folder())
            continue
        target = folder_paths.get_folder_paths(folder)[0]
        os.makedirs(target, exist_ok=True)
        # Download beside the model folder and move at the end, so a half file is never listed as a model.
        # HF_TOKEN from the environment is used by huggingface_hub when a model needs a login.
        waiting = os.path.join(folder_paths.models_dir, ".video_studio_download")
        moved = shutil.move(hf_hub_download(repo, path, local_dir=waiting), os.path.join(target, f"{name}.part"))  # copies when the model folder is on another disk
        os.replace(moved, os.path.join(target, name))
    return len(wanted)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Download the models for one Video Studio quality")
    parser.add_argument("--quality", choices=list(QUALITY_FILES), default="fast")
    parser.add_argument("--no-music", action="store_true")
    parser.add_argument("--tools", nargs="*", choices=list(TOOL_FILES), default=[], help="extra models for the editor")
    options = parser.parse_args()
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sys.argv = sys.argv[:1]  # folder_paths reads ComfyUI's own options
    sys.path.insert(0, root)
    done = 0
    for what in (options.quality, *options.tools):
        done += download(what, not options.no_music, lambda name, i, count: sys.stdout.write(f"Downloading {i} of {count}: {name}\n"))
    sys.stdout.write(f"All models are ready ({done} downloaded).\n")
