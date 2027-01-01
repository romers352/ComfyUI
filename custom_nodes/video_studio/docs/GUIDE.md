# Video Studio guide

Everything in detail. The [README](../README.md) is the short version.

- [Google Colab](#google-colab)
- [The Agent](#the-agent): [workflows](#workflows), [videos](#videos), [settings](#settings-of-the-agent)
- [The timeline editor](#the-timeline-editor): [pages](#pages), [your files](#your-files), [camera and speed](#camera-and-speed), [editing](#editing), [the AI page](#the-ai-page), [export](#export)
- [The cast](#the-cast)
- [Models](#models)
- [Limits](#limits)

## Google Colab

[Open the notebook](https://colab.research.google.com/github/romers352/ComfyUI/blob/feat/video-studio/custom_nodes/video_studio/Video_Studio_Colab.ipynb), or press **Colab** at the top right of ComfyUI, left of **Agent**. The button is not there when ComfyUI already runs in Colab.

1. **Set up** downloads ComfyUI and the models and starts it.
2. **Open ComfyUI** gives you a link to the full page, with the Agent and the editor. The cell keeps running and shows what ComfyUI does.
3. **Make a video** does it without ComfyUI's page: you type the request in the cell and the video appears below it.
4. **Change the video** changes that one by asking.

**Free Colab:** [Google does not allow](https://research.google.com/colaboratory/faq.html) free sessions to be used mainly through a web page and may end them without a warning. Cells 3 and 4 stay inside the notebook, which is the safer way. The other way is a paid plan. Every free session also ends by itself after some hours, so download the videos you like or switch on *save_to_google_drive* in cell 1.

### Its own web address

Cell 2 asks Cloudflare for an address such as `https://some-random-words.trycloudflare.com`. It needs no account and works on every device.

- The link ends with a key. Without the key the address shows nothing. **Whoever has the whole link can use your session, see its files and delete them**, so don't post it anywhere. It is also in the output of the cell, so don't share a copy of the notebook while the cell runs. With *save_to_google_drive* its files include the videos of earlier sessions in the folder *Video Studio* of your Drive.
- The address is new every time and closes when you stop the cell. The videos stay until the session ends.
- All that you send and see goes through Cloudflare's servers.
- The first opening can take a minute, because the page has about 550 files. If it stays at the Comfy logo for longer, one of them probably got lost on the way: reload the page (F5). Your browser keeps the files that arrived, so this is quicker. If it still does not open, reload once or twice more. Only then run the cell again and use the new link, because there your browser starts from the beginning.
- It is a free service without a guarantee. If it does not answer, run the cell again or choose *a new tab, through Google*. That way does not work in browsers that block cookies from other sites.

## The Agent

The **Agent** button at the top right, left of your profile, opens a chat on the right. In a wide window it is open from the start. Press *Download* in it once to get its model.

Write what you want in your own words. Your chats stay in this browser.

### Workflows

- **Build a workflow**: "Build an image-to-video workflow". The Agent opens a fitting one of ComfyUI's own workflows in a new tab and fills in your words and the files you attach. It only takes workflows that run on open models.
- **Change the open workflow**: "Set steps to 30 and blur the image before saving". One Ctrl+Z takes the whole change back.
- **Ask**: "Explain this workflow", "What does the selected node do?" or, after a failed run, *Ask why*.

The Agent looks at the pictures you attach (the last four), so you can ask "What is in this picture?" or "Write a prompt for a picture like this".

### Videos

Switch on **Video** below the text to get a whole video from an idea, with several shots, music, voice and subtitles. It appears in the chat, and **Edit on timeline** opens it in the editor.

With **Ask first** you see the shots before anything is made:

- Change the words, the order, what the voice says or the text on screen. Add or remove shots. *Text* adds text on screen to a shot.
- *Draw the shots* makes a picture of each one with the same video model, which takes much less time than the shot. With *Fast*, *Standard* and *With sound* the shot then starts from its picture. With the others the picture only shows how your words look.
- Press *Make the video*.

Attach a picture and the first shot starts from it (with the models *Fast*, *Standard* and *With sound*). Under the other options you choose the camera, lens, light and film look, or leave them on *Auto*.

### Settings of the Agent

The button beside *Video* holds two choices:

- **Ask first** (as it comes) shows a **Run the workflow** button. **Auto-run** starts the workflow when it is ready. It still waits for you when nobody has chosen the file of a new loader, when there is not enough memory, when a part of the change did not work, or when a node costs credits. If ComfyUI does not take the workflow, the Agent says so and the button stays. In Video mode, Auto-run makes the video without asking.
- **Model**: *Small* (Gemma 4 E2B, 5.2 GB) is quicker, *Large* (Gemma 4 E4B, 8.1 GB) answers better. *Default* takes the best one you have.

## The timeline editor

**Video Studio** in the left bar opens the editor with the edit you changed last. **My edits** at the top opens another one or starts a new one.

### Pages

The editor is [FableCut](https://github.com/ronak-create/FableCut) (MIT), split into six pages. Switch with the bar at the bottom or Shift+1 to Shift+6:

| Page | For |
| --- | --- |
| **Media** | All your files in large. One click plays a file, **+** puts it on the timeline |
| **Edit** | Cut, move and title your clips. Seldom used tools are under **More** |
| **AI** | The assistant, new shots, voice-over, subtitles and music |
| **Color** | Click a clip to see and grade it, with scopes and ready-made looks |
| **Audio** | Mixer, meters, the settings of the selected sound and 30 sound effects |
| **Export** | Make the finished video and watch it |

A window narrower than 700 pixels shows one panel at a time instead, with an **Assistant** button at the bottom.

### Your files

The list on the left fills itself:

- **Generated** holds every video, picture and sound that ComfyUI has made, newest first. New ones appear within ten seconds.
- **Assets** holds your own files with their folders: what you import here and what you load into ComfyUI (its `input` folder).
- **This edit** holds the files that the open edit uses, and folders you make for them.

Search by name, choose a folder, or show only videos, pictures, sounds or what is not used yet. Rest the mouse on a video and move it to look through it.

**⋯** on a file has more, such as *Continue this video with AI*. *Open its workflow in ComfyUI* brings back the workflow that made a file, in a new tab. Files hold their workflow unless ComfyUI runs with `--disable-metadata`.

### Camera and speed

**Camera** in the Inspector moves the camera on a finished clip, without an AI model: push in, pull out, crash zoom, pan, tilt, drift, roll, handheld, impact and focus in, in three strengths.

- Point at a move to see it on your own clip.
- *Pan left* turns the camera to the left, so the picture moves to the right, also in whole videos.
- A move takes the place of a zoom or a movement that the clip already has. *None* brings that back.

**Speed curve** slows a clip down in the middle or lets it speed up. The clip keeps its length.

### Editing

| To | Do this |
| --- | --- |
| Add files | Drop them straight onto the timeline |
| Copy, cut, paste, duplicate clips | Ctrl+C, Ctrl+X, Ctrl+V, Ctrl+D |
| Blend a clip with the one before it | Select it and press **Transition** |
| Close the gap a deleted clip leaves | Click the gap and press Delete |
| Put a clip between two others | Hold Ctrl+Shift while you drag it. The others make room, and a line shows where it goes |
| Keep clips together, separate them | Ctrl+G, Ctrl+Shift+G |
| Play a clip backwards with its sound | **Reverse** under Speed in the Inspector. *Play forwards* brings the original back |
| Type the text of a title | Double-click the title |
| Type a value | Double-click the number next to a slider |
| Move a keyframe | Drag the ◆ on the clip |
| Take out hiss and hum | **Noise** in the Inspector of a sound |
| Everything else for a clip, for example freeze a frame | Right-click it |
| Find a tool | The magnifying glass |

Ctrl+Z also takes back a new, removed, silent, hidden or locked track. Press `?` in the editor for its keys.

### The AI page

- **Assistant**: *Change it* ("remove shot 2, make everything warmer"), *Edit for me* (order, transitions, look, music, cuts on the beat for the shots you have), *New video* (all of it from one request). *Show me the shots first* lets you change them before they are made. Planned shots stay under *New video* until their video is made or you press *Discard*, also when you close the browser or plan another video. A shot without a description is not made. Ctrl+Z takes a change back.
- **Cast**: people, places and things that should look the same in every shot. [More below](#the-cast).
- **AI shot**: make a new shot in a gap, or redo the selected one. Choose its camera, lens, light and film look, and the picture it starts from (with *Fast*, *Standard* and *With sound*). *AI: continue this shot* in the right-click menu of a clip, or the button *Continue the selected shot*, starts from its last picture. These choices are words for the model: it follows them often, not always.
- **Improve the selected clip**: sharper and twice as large, smoother motion, or background removed.
- **Voice-over** (English), **Subtitles** (45 languages), **Music and beat**. The voice-over needs the package transformers 5.21 or later in the Python that runs ComfyUI: `pip install -U transformers`, or in the portable version for Windows `python_embeded\python.exe -m pip install -U transformers`.

**Takes**: *Takes to choose from* makes up to four versions of a shot. A clip that was made again or improved also keeps its earlier versions.

- Switch between them with **Take** at the top of the Inspector. The place, look and camera move of the clip stay.
- Sound that lies on lanes of its own stays there with its loudness, fades and effects, and plays the new version (nothing, if that has no sound). Only a noise reduction has to be chosen again. The earlier version still has it.
- If you change a clip while it is made again, your change stays and the new version waits under Take. An improved version waits in the list *Generated* then, because it shows the old part.

You can go on editing while the AI works. A result is added when you are not typing, dragging or exporting, and when the sequence it was made for is open. The AI never changes a locked lane or a clip that you changed meanwhile.

### Export

*Export* writes the video to `output/video_studio`. Projects are saved there too, by themselves. The copies that *Reverse* makes are in its folder `reversed`. A see-through clip cannot be reversed.

## The cast

Every shot is made alone, so without help a person looks different in each one. Save each person, place or thing once, with a name, a few words on how it looks and, if you like, a picture (also with *⋯ > Add to the cast* on a file). Then write `@Mia` in a request or a shot, or press the button with the name.

For a shot that names `@Mia`:

- Every video model reads behind your words how she looks.
- *Fast*, *Standard* and *With sound* can start from a picture. If Mia has one, FLUX.2 klein first draws how the shot begins, with her in it, and the shot starts from that. It looks at the pictures of the first four names. The others count with their words. *Draw* shows this picture before the video is made. A start picture that you choose yourself is never replaced.
- *Strong*, *Small* and *Best* cannot start from a picture, so they only use the words.

The cast is kept in `output/video_studio/cast.json`, for all your edits and for the Agent. When you change a look, *Redo the selected shot* and *Draw the shots* use the new one. A name cannot be changed later, because the shots know it.

Use pictures of real people only if they agree.

## Models

| Choice | Model | Graphics memory | Download | License |
| --- | --- | --- | --- | --- |
| Fast | Wan 2.2 5B with FastWan, 3 steps, 720p | 15 GB (free Colab) | about 14 GB | Apache-2.0, see below |
| Strong | Wan 2.2 14B with 4-bit weights, 4 steps, 480p | 15 GB (free Colab) | about 26 GB | Apache-2.0 |
| Small | Wan 2.1 1.3B, 30 steps, 480p | 15 GB (free Colab) | about 10 GB | Apache-2.0 |
| Standard | Wan 2.2 5B, 720p | 16 GB and up | about 18 GB | Apache-2.0 |
| Best | Wan 2.2 14B, 4 steps, 720p | 24 GB and up | about 38 GB | Apache-2.0 |
| With sound | LTX-2.5, 720p | 24 GB and up | about 40 GB | [LTX-2.x community license](https://huggingface.co/Lightricks/LTX-2.5) |

These come on top:

- The model of the Agent and the editor's Assistant: Gemma 4 (Apache-2.0), 5.2 GB. Videos with *Standard*, *Best* and *With sound* use the large one, 8.1 GB.
- Background music: ACE-Step 1.5, 10 GB.
- Pictures of the cast: [FLUX.2 klein 4B](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B) (Apache-2.0), 12.5 GB with its text encoder. It is only downloaded if you ask for it.
- The tools of the editor ask before they download theirs, from 20 MB to 1.6 GB.

**Which one for free Colab?** Start with *Fast*: it has the most pixels, the smoothest motion (24 pictures per second) and the shortest wait, and it can start from a picture. If people or their movements look wrong, try *Strong*: its model is almost three times as large. Its 4-bit files come from [PotatoForge](https://huggingface.co/PotatoForge/Wan2.2-T2V-A14B-W4A8), who has not compared their quality with the original, and we found no test of them on a T4. If ComfyUI stops with either of them, use *Small*.

**FastWan** is what lets *Fast* finish in 3 steps. Its [makers](https://huggingface.co/FastVideo/FastWan2.2-TI2V-5B-FullAttn-Diffusers) give it the Apache-2.0 license. The converted file comes from [Kijai](https://huggingface.co/Kijai/WanVideo_comfy), whose page names no license.

**LTX-2.5** needs a Hugging Face account: accept its license on the model page and start ComfyUI with your token in the `HF_TOKEN` environment variable. In Colab, add `HF_TOKEN` under Secrets. Read the license before you earn money with its videos: commercial use is free only for companies with less than 10 million US dollars of yearly revenue.

### How long it takes

For one shot of 5 seconds on the free T4 GPU. A video of 10 seconds has two or three shots. Music, voice and the first loading of the models come on top.

| Choice | Time for a shot | Where the number comes from |
| --- | --- | --- |
| Fast | more than 10 minutes | the first real run in Colab. The exact time was not written down |
| Strong | not known yet | nobody has tried it on a T4. We expect it to be slower than *Fast* |
| Small | up to 31 minutes | [another notebook](https://github.com/Isi-dev/Google-Colab_Notebooks/blob/main/Wan2_1_1_3B_T2V_Free.ipynb) with the same model and size |

## Limits

- The Agent reads the workflow, your words and the pictures you attach. It does not see videos or results and does not search the web. Small models make mistakes, so look at a change before you run it.
- Videos made from a request are at most 2 minutes. Each AI shot is at most 5 seconds.
- Only *With sound* makes clips with sound, the others are silent. Music and voice are added on the timeline.
- The editor is made for Chrome and Edge (FableCut asks for a Chromium browser) and a window at least 700 pixels wide. Narrower ones show one panel at a time.
- HDR clips, as many phones record them, come out in normal (SDR) colors.
- Export runs in the browser page. Keep the page open until it is finished. The disk needs at least 200 MB of free space.
