# ADR-001: Use FableCut as the timeline editor

2026-12-27 | Status: Accepted | Decided by the owner of this repository

## Context

Video Studio had its own small editor: one video track, titles, music. The owner asked for an existing open-source editor with an MIT license, with AI features added. It must run inside ComfyUI's page and in Colab, without a second server and without the internet.

## Options

- **A: FableCut** (MIT). Plain JavaScript files without a build step. Many tracks, keyframes, color grading, captions, undo, sequences. The project is one JSON document, which suits an assistant. It expects its own Node.js server.
- **B: Keep our own editor** and add features one by one. Full control, but years behind on features.
- **C: Editors made with React or similar.** They need a build step and packages, which this repository does not have.

## Decision

A. Its files are copied into `editor/` and served by ComfyUI. `editor/studio/shim.js` answers the calls that went to its server, `editor/studio/panel.js` adds our Assistant panel, `editor/studio/pages.js` and `pages.css` show the panels in six pages. Its own files are changed in as few places as possible, listed in `editor/CHANGES.md`.

## Consequences

- Good: a full editor at once, offline, with no new Python or JavaScript packages.
- Accepted debt: FableCut is young and changes often. Updates are copied by hand. `panel.js` replaces some of its global functions, so an update can break them; `tests/test_editor.py` finds missing changes, not every changed behaviour.
- Accepted debt: about 4 MB of files in the repository, half of it fonts and sounds. Only Chromium browsers are supported by FableCut.
- Pictures are drawn in the browser during export, so the page must stay open.

## Look at this again when

FableCut stops being developed, or an update takes more than a day to put in.
