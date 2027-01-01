<div align="center">

# Video Studio

**Describe a video, get a finished one. Then edit it on a real timeline.**

An add-on for [ComfyUI](https://github.com/Comfy-Org/ComfyUI), the free program that runs AI models on your own graphics card.<br>
Open models only, on your own computer or in Google Colab.

[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/romers352/ComfyUI/blob/feat/video-studio/custom_nodes/video_studio/Video_Studio_Colab.ipynb)

[Start](#start) · [What it does](#what-it-does) · [Models](#models) · [Limits](#limits) · [Full guide](docs/GUIDE.md)

<img src="docs/edit.webp" width="100%" alt="The editor: generated clips on the left, the preview in the middle, the settings of the selected clip on the right, and a timeline with titles, six shots, music and sound below">

<sub>The robot film in these pictures was drawn by a script, not made by an AI model. The screens are real.</sub>

</div>

## Start

### In Google Colab

1. [Open the notebook](https://colab.research.google.com/github/romers352/ComfyUI/blob/feat/video-studio/custom_nodes/video_studio/Video_Studio_Colab.ipynb) and choose **Runtime → Change runtime type → T4 GPU**. That one is free.
2. Run cell 1. It downloads the models (about 29 GB for *Fast* with music), so it takes several minutes in every new session.
3. Run cell 2 and press **Open ComfyUI**. It opens in a new tab at its own web address, with the Agent and the editor. Keep the link to yourself: whoever has it can use your session.

You can also stay in the notebook: type your idea in cell 3 and run it. The video appears below the cell. That is the safer way with free Colab, because [Google does not allow free sessions](docs/GUIDE.md#google-colab) to be used mainly through a web page and may end them.

### On your own computer

Look at the [models](#models) first. Without a strong graphics card, use Colab.

1. Install [Git](https://git-scm.com/downloads) and [Python](https://www.python.org/downloads/) 3.12 to 3.14, then run this in a terminal (Windows: the Command Prompt, not PowerShell. macOS and Linux: write `python3`):

   ```bash
   git clone -b feat/video-studio https://github.com/romers352/ComfyUI.git
   cd ComfyUI
   python -m venv .venv
   ```

2. Switch the new Python environment on. Windows: `.venv\Scripts\activate`. macOS and Linux: `source .venv/bin/activate`. To start ComfyUI again another day, do this in the folder `ComfyUI` and then only `python main.py`.
3. Install PyTorch with the command for your graphics card: [NVIDIA](../../docs/installation.md#nvidia), [AMD on Windows](../../docs/installation.md#amd-gpus-windows-rocm-100), [AMD on Linux](../../docs/installation.md#amd-gpus-linux) or [Intel](../../docs/installation.md#intel-gpus-windows-and-linux). You need only that command from there. On a Mac it is `pip install --pre torch torchvision torchaudio --extra-index-url https://download.pytorch.org/whl/nightly/cpu`, and later choose the model *Small* or *Standard*: *Fast* can stop while it loads there ([open problem of ComfyUI](https://github.com/Comfy-Org/ComfyUI/pull/18070)).
4. Install the rest and start:

   ```bash
   pip install -r requirements.txt
   python main.py
   ```

5. Open the address it shows. The **Agent** is the panel on the right. If it is closed, press **Agent** at the top right. Press *Download* in it to get its model.

**You have ComfyUI already?** [Download this branch](https://github.com/romers352/ComfyUI/archive/refs/heads/feat/video-studio.zip), copy its folder `custom_nodes/video_studio` into your own `custom_nodes` and restart ComfyUI. It is made for ComfyUI 0.50.0 and needs no extra packages. Only the voice-over needs a recent one, [transformers 5.21 or later](docs/GUIDE.md#the-ai-page).

### Your first video

1. Switch on **Video** below the text field of the Agent. Press *Download* again to get the video model and the music.
2. Type your idea and send it. The Agent shows you the shots.
3. Change what you like, then press *Make the video*. It appears in the chat, and *Edit on timeline* opens it in the editor.

## What it does

### Ask for a video, or for a workflow

Write one sentence. The Agent plans the shots, you change what you don't like, and it makes the clips, the music, the voice and the subtitles. It also builds and changes ComfyUI workflows (the chains of steps that ComfyUI runs), and explains why one failed. It runs on your own machine (or in your Colab), so there is no price per message.

<img src="docs/agent.webp" width="100%" alt="ComfyUI with the Agent panel on the right: four planned shots, each with a drawing and its description. At the top right are the buttons Colab and Agent and the profile">

### Keep your characters

Save a person, a place or a thing once, with a few words and a picture. Then write `@Robo` in any shot, and the video model is told each time how Robo looks. *Fast*, *Standard* and *With sound* also start the shot from a drawing made with your picture.

<img src="docs/cast.webp" width="100%" alt="The AI page of the editor with the cast: Robo and The dome, each with a picture and a description">

### Edit like in a normal video editor

Cut, trim, move, transitions, titles, keyframes, many tracks, camera moves, color grading with scopes, a sound mixer and export. Everything ComfyUI makes appears in the list on the left by itself. You can also ask: "remove shot 2 and make everything warmer".

| Media: all your clips and files | Color: wheels, looks and scopes |
| --- | --- |
| <img src="docs/media.webp" alt="The Media page: a grid of generated clips on the left and a large preview on the right"> | <img src="docs/color.webp" alt="The Color page: waveform and vectorscope, the preview, and color wheels"> |

More: voice-over, subtitles in 45 languages, music and cuts on the beat, sharper or smoother clips, background removal, noise reduction, several takes of a shot. The [guide](docs/GUIDE.md) explains all of it.

## Models

You choose one. The first time you need it, you are asked to download it.

| Choice | Model | Graphics memory | Download | License |
| --- | --- | --- | --- | --- |
| **Fast** (start here) | Wan 2.2 5B with FastWan, 720p | 15 GB (free Colab) | about 14 GB | [Apache-2.0](docs/GUIDE.md#models) |
| **Strong** | Wan 2.2 14B made smaller, 480p | 15 GB (free Colab) | about 26 GB | Apache-2.0 |
| **Small** | Wan 2.1 1.3B, 480p | 15 GB (free Colab) | about 10 GB | Apache-2.0 |
| **Standard** | Wan 2.2 5B, 720p | 16 GB and up | about 18 GB | Apache-2.0 |
| **Best** | Wan 2.2 14B, 720p | 24 GB and up | about 38 GB | Apache-2.0 |
| **With sound** | LTX-2.5, 720p | 24 GB and up | about 40 GB | [its own](docs/GUIDE.md#models) |

These come on top when you use them: the model of the Agent and the editor's Assistant (Gemma 4, 5.2 GB, or 8.1 GB for videos with *Standard*, *Best* and *With sound*), music (ACE-Step 1.5, 10 GB) and pictures of your characters (FLUX.2 klein, 12.5 GB).

*With sound* needs a free Hugging Face account and a token. [How to set it up](docs/GUIDE.md#models)

The graphics memory is an estimate. *Small* and *Fast* have made videos in Colab, *Strong* has not been tried yet. The first shot with *Fast* took [more than 10 minutes](docs/GUIDE.md#how-long-it-takes) there. Another notebook needs up to 31 minutes for a shot of 5 seconds with *Small*.

## Limits

- Videos made from one request are at most 2 minutes, each AI shot at most 5 seconds.
- Only *With sound* makes clips with sound. For the others, music and voice are added on the timeline.
- The Agent uses a small model and makes mistakes. Look at a change before you run it.
- The editor is made for Chrome and Edge. In a window narrower than 700 pixels it shows one panel at a time.

[All limits](docs/GUIDE.md#limits)

## Credits and license

- [ComfyUI](https://github.com/Comfy-Org/ComfyUI) runs everything. Video Studio is part of this fork and has its license, [GPL-3.0](../../LICENSE).
- [FableCut](https://github.com/ronak-create/FableCut) is the editor ([MIT](editor/LICENSE)). [Why this one](docs/ADR-001-fablecut.md)
- The fonts have [their own licenses](editor/library/fonts/LICENSES.md), and so do the models.

## Tests

```
pip install pytest
python -m pytest custom_nodes/video_studio/tests
```

Node.js is needed for the tests of the page's scripts.
