# Video Studio

Describe a video and get a finished one: a local assistant plans the shots, builds the ComfyUI workflow, runs it, and joins the clips on a timeline. Then edit it like in a normal video editor, by hand or by asking. Everything runs on open models on your own machine or in Colab.

## Google Colab

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/romers352/ComfyUI/blob/master/custom_nodes/video_studio/Video_Studio_Colab.ipynb)

- **Free Colab**: run cells 1 to 3. You type the request in a cell and the video appears below it, with music, voice and subtitles if you want.
- **Paid Colab**: cell 4 opens the full page with the assistant and the timeline editor.

[Google's rules](https://research.google.com/colaboratory/faq.html) let it end free sessions that make content through a web page. That is why the free way stays inside the notebook.

## Your own computer

Start ComfyUI as usual. The **Agent** button at the top right, left of your profile, opens a chat on the right. In a wide window it is open from the start. Press *Download* in it once to get its model.

Write what you want in your own words:

- **Build a workflow**: "Build an image-to-video workflow". The agent opens a fitting one of ComfyUI's own workflows in a new tab and fills in your words and the files you attach. It only takes workflows that run on open models.
- **Change the open workflow**: "Set steps to 30 and blur the image before saving". One Ctrl+Z takes the whole change back.
- **Ask**: "Explain this workflow", "What does the selected node do?" or, after a failed run, *Ask why*.
- **Video**: switch it on below the text to get a whole video from an idea, with several shots, music, voice and subtitles. It appears in the chat, and **Edit on timeline** opens it in the editor.

The agent looks at the pictures you attach (the last four), so you can ask "What is in this picture?" or "Write a prompt for a picture like this".

The button beside *Video* holds two choices:

- **Ask first** (as it comes) shows a **Run the workflow** button. **Auto-run** starts the workflow when it is ready. It still waits for you when nobody has chosen the file of a new loader, when there is not enough memory, when a part of the change did not work, or when a node costs credits. If ComfyUI does not take the workflow, the agent says so and the button stays.
- **Model**: *Small* (Gemma 4 E2B, 5.2 GB) is quicker, *Large* (Gemma 4 E4B, 8.1 GB) answers better. *Default* takes the best one you have.

In Video mode, **Ask first** shows you the shots before anything is made: change the words, the order, what the voice says or the text on screen, add or remove shots, then press *Make the video*. *Text* adds text on screen to a shot. *Draw the shots* makes a picture of each one with the same video model, which takes much less time than the shot. With *Standard* and *With sound* the shot then starts from its picture; with the others the picture only shows how your words look. **Auto-run** makes the video without asking.

Your chats stay in this browser.

Attach a picture in Video mode and the first shot starts from it (with the models *Standard* and *With sound*). Under the other options you choose the camera, lens, light and film look, or leave them on *Auto*.

**Video Studio** in the left bar opens the timeline editor with the edit you changed last. **My edits** at the top of the editor opens another one or starts a new one.

## The timeline editor

The editor is [FableCut](https://github.com/ronak-create/FableCut) (MIT), split into six pages. Switch with the bar at the bottom or Shift+1 to Shift+6:

| Page | For |
| --- | --- |
| **Media** | All your files in large. One click plays a file, **+** puts it on the timeline |
| **Edit** | Cut, move and title your clips. Seldom used tools are under **More** |
| **AI** | The assistant, new shots, voice-over, subtitles and music |
| **Color** | Click a clip to see and grade it, with scopes and ready-made looks |
| **Audio** | Mixer, meters, the settings of the selected sound and 30 sound effects |
| **Export** | Make the finished video and watch it |

The list on the left fills itself:

- **Generated** holds every video, picture and sound that ComfyUI has made, newest first. New ones appear within ten seconds.
- **Assets** holds your own files with their folders: what you import here and what you load into ComfyUI (its `input` folder).
- **This edit** holds the files that the open edit uses, and folders you make for them.

Search by name, choose a folder, or show only videos, pictures, sounds or what is not used yet. Rest the mouse on a video and move it to look through it. **⋯** on a file has more, such as *Continue this video with AI*. *Open its workflow in ComfyUI* brings back the workflow that made a file, in a new tab. Files hold their workflow unless ComfyUI runs with `--disable-metadata`.

**Camera** in the Inspector moves the camera on a finished clip, without an AI model: push in, pull out, crash zoom, pan, tilt, drift, roll, handheld, impact and focus in, in three strengths. Point at a move to see it on your own clip. *Pan left* turns the camera to the left, so the picture moves to the right, also in whole videos. A move takes the place of a zoom or a movement that the clip already has; *None* brings that back. **Speed curve** slows a clip down in the middle or lets it speed up; the clip keeps its length.

Good to know: files can be dropped straight onto the timeline. Ctrl+C, Ctrl+X, Ctrl+V and Ctrl+D copy, cut, paste and duplicate clips. **Transition** blends the selected clip with the one before it. Click the gap a deleted clip leaves and press Delete to close it. Hold Ctrl+Shift while you drag a clip to put it between two others: they make room, and a line shows where it goes. Ctrl+G keeps the selected clips together, Ctrl+Shift+G separates them. **Reverse** under Speed in the Inspector plays a clip backwards with its sound, and *Play forwards* brings the original back. Ctrl+Z also takes back a new, removed, silent, hidden or locked track. Right-click a clip for the rest, for example to freeze a frame. Double-click a title to type its text, or the number next to a slider to type a value. Drag a ◆ on a clip to move a keyframe. **Noise** in the Inspector of a sound takes out hiss and hum. The magnifying glass finds every tool.

A window narrower than 700 pixels shows one panel at a time instead, with an **Assistant** button at the bottom.

What the **AI** page adds to FableCut:

- **Assistant**: *Change it* ("remove shot 2, make everything warmer"), *Edit for me* (order, transitions, look, music, cuts on the beat for the shots you have), *New video* (all of it from one request; *Show me the shots first* lets you change them before they are made). Planned shots stay under *New video* until their video is made or you press *Discard*, also when you close the browser or plan another video. A shot without a description is not made. Ctrl+Z takes a change back.
- **Cast**: people, places and things that should look the same in every shot. Save each one once, with a name, a few words on how it looks and, if you like, a picture (also with *⋯ > Add to the cast* in the pool). Then write `@Mia` in a request or a shot, or press the button with the name. More on this below.
- **AI shot**: make a new shot in a gap, or redo the selected one. Choose its camera, lens, light and film look, and the picture it starts from. *AI: continue this shot* in the right-click menu of a clip or the button *Continue the selected shot* starts from its last picture. These choices are words for the model: it follows them often, not always. The picture works with *Standard* and *With sound*.
- **Takes**: *Takes to choose from* makes up to four versions of a shot. A clip that was made again or improved also keeps its earlier versions. Switch between them with **Take** at the top of the Inspector: the place, look and camera move of the clip stay. Sound that lies on lanes of its own stays there with its loudness, fades and effects, and plays the new version (nothing, if that has no sound). Only a noise reduction has to be chosen again; the earlier version still has it. If you change a clip while it is made again, your change stays and the new version waits under Take. An improved version waits in the list *Generated* then, because it shows the old part.
- **Improve the selected clip**: sharper and twice as large, smoother motion, or background removed.
- **Voice-over** (English), **Subtitles** (45 languages), **Music and beat**.

You can go on editing while the AI works. A result is added when you are not typing, dragging or exporting, and when the sequence it was made for is open. The AI never changes a locked lane or a clip that you changed meanwhile.

*Export* writes the video to `output/video_studio`. Projects are saved there too, by themselves. The copies that *Reverse* makes are in its folder `reversed`; a see-through clip cannot be reversed. Press `?` in the editor for its keys.

### The cast

Every shot is made alone, so without help a person looks different in each one. For a shot that names `@Mia`:

- Every video model reads behind your words how she looks.
- *Standard* and *With sound* can start from a picture. If Mia has one, FLUX.2 klein first draws how the shot begins, with her in it, and the shot starts from that. It looks at the pictures of the first four names; the others count with their words. *Draw* shows this picture before the video is made. A start picture that you choose yourself is never replaced.
- *Small* and *Best* cannot start from a picture, so they only use the words.

The cast is kept in `output/video_studio/cast.json`, for all your edits and for the agent. When you change a look, *Redo the selected shot* and *Draw the shots* use the new one. A name cannot be changed later, because the shots know it.

Use pictures of real people only if they agree.

## Models

| Choice | Model | Download | License |
| --- | --- | --- | --- |
| Small | Wan 2.1 1.3B | about 10 GB | Apache-2.0 |
| Standard | Wan 2.2 5B | about 18 GB | Apache-2.0 |
| Best | Wan 2.2 14B, 4 steps | about 38 GB | Apache-2.0 |
| With sound | LTX-2.5 | about 40 GB | [LTX-2.x community license](https://huggingface.co/Lightricks/LTX-2.5) |

The assistant (Gemma 4, Apache-2.0, from 5.2 GB) and background music (ACE-Step 1.5, 10 GB) come on top. The tools of the editor ask before they download theirs, from 20 MB to 1.6 GB. Pictures of the cast need [FLUX.2 klein 4B](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B) (Apache-2.0, 12.5 GB with its text encoder); it is only downloaded if you ask for it.

Read the LTX-2.x license before you earn money with its videos: commercial use is free only for companies with less than 10 million US dollars of yearly revenue.

LTX-2.5 needs a Hugging Face account: accept its license on the model page and start ComfyUI with your token in the `HF_TOKEN` environment variable. In Colab, add `HF_TOKEN` under Secrets.

## Limits

- The agent reads the workflow, your words and the pictures you attach. It does not see videos or results and does not search the web. Small models make mistakes, so look at a change before you run it.
- Videos made from a request are at most 2 minutes. Each AI shot is at most 5 seconds.
- Small, Standard and Best make silent clips. Music and voice are added on the timeline.
- The editor is made for Chrome and Edge (FableCut asks for a Chromium browser) and a window at least 700 pixels wide.
- HDR clips, as many phones record them, come out in normal (SDR) colors.
- Export runs in the browser page. Keep the page open until it is finished. The disk needs at least 200 MB of free space.

## Tests

```
python -m pytest custom_nodes/video_studio/tests
```

Node.js is needed for the tests of the page's scripts.
