// Changes to an editor project: what the assistant asks for, and putting new clips in their place.
// Plain functions on a project object, without a page, so the tests can run them in Node.
"use strict";

const StudioOps = (() => {
  const { mediaTimeAt, timeFor, kfChannel, shiftMasks, hasSourceTime } = typeof module === "object" ? require("../edit-ops.js") : FableCutEdit;
  const { straighten, KEYED } = typeof module === "object" ? require("../mask.js") : FableCutMask;
  const { hasPathHandles, positionAt } = typeof module === "object" ? require("../motion.js") : FableCutMotion;
  const LANES = ["V3", "V2", "V1", "A1", "A2", "A3", "A4"].map((id) => ({ id, kind: id[0] === "V" ? "video" : "audio" }));
  const OVERLAPS = { dissolve: "fade", wipe: "wipe", slide: "slide-left", zoom: "cross-zoom", blur: "blur", glitch: "glitch" }; // ours: the editor's
  const SHORTEST = 0.1;
  const round = (value) => Math.round(value * 1e4) / 1e4;
  const end = (clip) => clip.start + clip.duration;
  const played = (clip, seconds) => mediaTimeAt(clip, clip.start + seconds) - clip.in; // how much of its file a clip shows in that time
  // Its mean speed. For a speed curve that is the one chosen for it, unless a part was cut off: the keys are rounded
  function meanSpeed(clip, shown = played(clip, clip.duration)) {
    const { curve, speed = 1 } = clip.props, mean = shown / clip.duration;
    return !clip.keyframes?.speed?.length || (curve && Math.abs(mean - speed) < 1e-3 * speed / Math.min(1, clip.duration)) ? speed : Math.round(mean * 1e6) / 1e6;
  }
  const lanes = (doc) => (doc.tracks?.length ? doc.tracks : LANES);
  const mediaOf = (doc, clip) => doc.media.find((item) => item.id === clip.mediaId);
  const isLocked = (doc, clip) => !!clip.locked || !!doc.lockedTracks?.includes(clip.track);
  const put = (clip, key, value) => { if (Math.abs(clip[key] - value) > 1e-4) clip[key] = round(value); }; // leaves alone what is right already
  const newId = (doc) => {
    let id;
    do id = `s_${Math.random().toString(36).slice(2, 9)}`; while (doc.clips.some((clip) => clip.id === id));
    return id;
  };

  // The shots are the pictures on V1, or on the lowest lane that has any. A title card between them has its place in the row too,
  // but a title that lies over a shot moves with it, as on any other lane.
  const isPicture = (clip) => ["video", "image", "svg", "comp"].includes(clip.kind);
  const shots = (doc) => row(doc).filter(isPicture);
  function row(doc) {
    const lane = lanes(doc).filter(({ kind }) => kind === "video").map(({ id }) => id).reverse().find((id) => doc.clips.some((clip) => clip.track === id && isPicture(clip)));
    const all = doc.clips.filter((clip) => clip.track === (lane || "V1")), pictures = all.filter(isPicture);
    const covered = (clip) => pictures.some((shot) => Math.abs(clip.start + clip.duration / 2 - shot.start - shot.duration / 2) < shot.duration / 2 - 0.01);
    return all.filter((clip) => isPicture(clip) || !covered(clip)).sort((a, b) => a.start - b.start);
  }

  // A clip and its separated sound, which the editor keeps linked
  const withSound = (doc, clip) => doc.clips.filter((other) => other === clip
    || (clip.linkGroup && other.linkGroup === clip.linkGroup && Math.abs(other.start - clip.start) < 0.01 && Math.abs(other.duration - clip.duration) < 0.01));
  const hasSound = (doc, clip) => withSound(doc, clip).length === 1 && !!mediaOf(doc, clip)?.audioChannels;

  function find(doc, id) {
    const clip = doc.clips.find((other) => other.id === id);
    if (!clip) throw new Error("this clip is gone");
    return clip;
  }

  const freeLane = (doc, kind, start, stop, above) => laneFor(doc, kind, [{ start, duration: stop - start }], above);
  function laneFor(doc, kind, clips, above = null) {
    const all = lanes(doc), rows = all.filter((lane) => lane.kind === kind).map(({ id }) => id);
    if (kind === "video") rows.reverse(); // from the bottom up
    const free = rows.slice(above ? rows.indexOf(above) + 1 : 0).find((id) => !doc.lockedTracks?.includes(id) && !doc.disabledTracks?.includes(id) && !doc.clips.some((other) => other.track === id && clips.some((clip) => other.start < end(clip) - 1e-3 && end(other) > clip.start + 1e-3)));
    if (free) return free;
    const letter = kind === "video" ? "V" : "A", numbers = rows.map((id) => Number(id.slice(1)) || 0);
    const lane = { id: `${letter}${Math.max(0, ...numbers) + 1}`, kind };
    doc.tracks = kind === "video" ? [lane, ...all] : [...all, lane];
    return lane.id;
  }

  // ---------- the order and length of the shots ----------

  // Change the row of shots. `change` gets the row, the gap before each shot (below 0: they share a transition) and the
  // riders: titles and sounds that lie on a shot and move with it. Music and a logo that ended with the video still do.
  function relay(doc, change) {
    const list = row(doc), before = [...list], first = list[0]?.start || 0;
    const gaps = new Map(list.map((clip, i) => [clip, i ? touch(clip.start - end(list[i - 1])) : 0]));
    gaps.set(null, first); // where the row begins
    const finish = Math.max(0, ...list.map(end)), songs = new Set(music(doc)), score = new Set(), riders = [], toEnd = [];
    // Music that began with the video, and the pieces that follow it on its lane
    for (const clip of [...songs].sort((a, b) => a.start - b.start)) if (clip.start <= first + 0.5 || [...score].some((other) => other.track === clip.track && Math.abs(clip.start - end(other)) < 0.5)) score.add(clip);
    for (const clip of doc.clips) {
      if (list.includes(clip)) continue;
      const late = clip.props.caption ? 0.5 : 0.05; // a caption stays a moment longer than its last word
      // An unlinked sound that is still in step with its picture belongs to it, unless it goes on under a whole other shot
      const own = before.length > 1 && songs.has(clip) && before.find((shot) => inStep(clip, shot) && clip.start < end(shot) && end(clip) > shot.start);
      const tied = (clip.linkGroup && before.find((shot) => withSound(doc, shot).includes(clip))) || (own && !before.some((shot) => shot !== own && fills(clip, shot)) && own);
      const inside = tied || before.findLast((shot) => clip.start >= shot.start - 0.05 && clip.start < end(shot) && end(clip) <= end(shot) + late);
      // What reaches over a cut goes with the shot it begins on, but music that began with the video and a logo over all shots stay
      const begins = before.findLast((shot) => clip.start >= shot.start - 0.05 && clip.start < end(shot) - 0.05);
      const film = !inside && before.at(-1) !== begins && clip.start <= before.at(-1)?.start + 0.05 && end(clip) > finish - 0.5; // to the end of the video
      const wide = film || (!inside && before.some((shot) => shot !== begins && fills(clip, shot)));
      const song = score.has(clip) && !tied;
      const host = inside || (!song && !(film && begins === before[0]) && begins);
      const pinned = before.length && Math.abs(end(clip) - finish) < 0.5 && (song || (film && !clip.props.caption && (songs.has(clip) || !hasSourceTime(clip))));
      if (pinned) toEnd.push([clip, song ? 0 : end(clip) - finish, songs.has(clip) || clip.start < end(before[0]) ? Infinity : clip.duration]); // a title over the last cuts never gets longer
      if (pinned && song) continue;
      const loose = before.length && !song && !begins && !inside && clip.start > first; // on black: in the gap before a shot, or behind the last one (no host)
      const next = loose && before.find((shot) => shot.start > clip.start);
      if (host || loose) riders.push({ clip, host: host || next || null, offset: clip.start - (host || next || { start: finish }).start, across: !inside, wide, tied, alone: !covers(doc, clip, tied) });
    }
    before.forEach(unblend);
    change(list, gaps, riders, before);
    const gone = new Set(before.filter((clip) => !list.includes(clip)));
    for (const { clip, host, cut, across } of riders) if (!across && (cut || (gone.has(host) && isPicture(host)))) gone.add(clip); // what lay on a title card stays
    doc.clips = doc.clips.filter((clip) => !gone.has(clip));
    list.forEach((clip, i) => {
      if (!i) {
        if (gaps.get(clip) < 0) delete clip.transitionIn; // it blended with a shot that is no longer before it
        return put(clip, "start", gaps.get(null));
      }
      const last = list[i - 1], blends = clip.transitionIn || last === before[before.indexOf(clip) - 1]; // an overlap without a transition does not go to a new neighbour
      const gap = blends || !(gaps.get(clip) < 0) ? Math.max(gaps.get(clip) || 0, -clip.duration / 2, -last.duration / 2) : 0; // never three shots at once
      if (gap < 0 && gap !== gaps.get(clip) && clip.transitionIn?.duration > -gap) clip.transitionIn = { ...clip.transitionIn, duration: round(-gap) };
      put(clip, "start", Math.max(0, end(last) + gap));
    });
    const last = Math.max(0, ...list.map(end));
    for (const { clip, host, offset, across, wide } of riders) {
      const next = before[before.indexOf(host) + 1];
      if (across && gone.has(host)) { if (offset > -0.06 && next && !gone.has(next)) put(clip, "start", next.start); } // it reached into the next one
      else if (!wide || next === list[list.indexOf(host) + 1]) put(clip, "start", Math.max(0, (host ? host.start : last) + offset)); // over several shots: only while they stay together
    }
    for (const { clip, alone, tied } of riders) if (alone && !gone.has(clip) && covers(doc, clip, tied)) clip.track = freeLane(doc, clip.kind === "audio" ? "audio" : "video", clip.start, end(clip), clip.track);
    if (Math.abs(last - finish) > 1e-3) for (const [clip, over, most] of toEnd) {
      const spare = hasSourceTime(clip) ? (mediaOf(doc, clip)?.duration ?? Infinity) - clip.in : Infinity;
      const length = Math.min(last + over - clip.start, spare, most);
      if (length > SHORTEST && (clip.props.speed || 1) === 1 && !isLocked(doc, clip)) fitEnd(clip, length);
    }
    settle(doc, list);
  }

  const touch = (gap) => (Math.abs(gap) < 1e-3 ? 0 : gap); // starts are kept with 4 digits and lengths are not, so shots that touch seem to have a tiny gap or overlap
  const fills = (clip, shot) => clip.start <= shot.start + 0.05 && end(clip) >= end(shot) - 0.05;
  const inStep = (clip, shot) => clip.mediaId === shot.mediaId && Math.abs(clip.start - clip.in / (clip.props.speed || 1) - shot.start + shot.in / (shot.props.speed || 1)) < 0.05;
  // Lies on another clip of its lane. The sounds of two shots may, where the shots blend; a caption may a little
  const beside = (doc, sound, shot) => sound.linkGroup && doc.clips.some(({ kind, linkGroup, track }) => kind !== "audio" && linkGroup === sound.linkGroup && track === shot.track);
  const covers = (doc, clip, shot = null) => doc.clips.some((other) => other !== clip && other.track === clip.track && !(shot && beside(doc, other, shot))
    && Math.min(end(other), end(clip)) - Math.max(other.start, clip.start) > (clip.props.caption ? Math.min(other.duration, clip.duration) / 2 : 1e-3));

  // Another length, and what fades out at the end still does. A slower fall than 5 seconds is the level of the music, not a fade
  function fitEnd(clip, length) {
    const by = length - clip.duration;
    for (const name of ["volume", "opacity"]) {
      const keys = clip.keyframes?.[name];
      if (Math.abs(by) < 1e-4 || !(keys?.length > 1) || Math.abs(keys.at(-1).t - clip.duration) > 0.5 || keys.at(-1).v >= keys.at(-2).v || keys.at(-1).t - keys.at(-2).t > 5) continue;
      const tail = keys.slice(-2).map((key) => ({ ...key, t: round(Math.max(0, key.t + by)) }));
      clip.keyframes[name] = [...keys.slice(0, -2).filter((key) => key.t < tail[0].t), ...tail];
    }
    put(clip, "duration", length);
  }

  // Two shots that overlap also blend their sound. The marks tell these keyframes from the user's own.
  const unblend = (clip) => {
    const keys = clip.keyframes?.volume, at = keys?.findIndex((key) => key.studio) ?? -1; // from the mark on it is the fade
    if (at > 0) clip.keyframes.volume = keys.slice(0, at); else if (!at) delete clip.keyframes.volume;
  };
  function settle(doc, list = row(doc)) {
    const sounds = list.map((clip) => withSound(doc, clip).filter((part) => part !== clip && part.kind === "audio"));
    for (const part of sounds.flat()) for (const side of ["transitionIn", "transitionOut"]) if (part[side]?.studio) delete part[side];
    list.forEach((clip, i) => {
      const next = list[i + 1], shared = next ? touch(round(end(clip) - next.start)) : 0, level = clip.props.volume ?? 1;
      unblend(clip);
      const own = clip.keyframes?.volume || []; // the user's keyframes, as far as they end before the blend
      if (shared > 0 && hasSound(doc, clip) && !(own.at(-1)?.t >= clip.duration - shared)) {
        clip.keyframes = { ...clip.keyframes, volume: [...own, { t: round(clip.duration - shared), v: own.at(-1)?.v ?? level, ease: "linear", studio: true }, { t: clip.duration, v: 0, ease: "linear" }] };
      }
      if (shared > 0) { // separated sound fades on its own lanes
        for (const part of sounds[i]) part.transitionOut ??= { type: "fade", duration: shared, studio: true };
        for (const part of sounds[i + 1]) part.transitionIn ??= { type: "fade", duration: shared, studio: true };
      }
      if (i === 0 && clip.transitionIn?.studio) delete clip.transitionIn;
      // through black: this shot fades out before the next one fades in
      if (clip.transitionOut?.studio) delete clip.transitionOut;
      if (shared <= 0 && next?.transitionIn?.studio && next.transitionIn.type === "fade") clip.transitionOut ??= { ...next.transitionIn };
    });
  }

  function indexIn(list, doc, id) {
    const i = list.indexOf(find(doc, id));
    if (i < 0) throw new Error("this clip is not a shot");
    return i;
  }

  // The keyframes between two times, with the value at both. A curve that is cut through becomes short straight pieces.
  function cutKeys(clip, name, from, to) {
    const keys = clip.keyframes[name], numbers = keys.every((key) => typeof key.v === "number");
    const path = (name === "x" || name === "y") && hasPathHandles(clip); // a drawn path: its handles belong to whole curves
    const value = (t) => (path ? round(positionAt(clip, t)[name]) : numbers ? round(kfChannel(clip, name, t)) : (keys.findLast((key) => key.t <= t) || keys[0]).v);
    const made = [{ ...keys.find((key) => key.t === from), t: 0, v: value(from), ease: "linear" }];
    keys.forEach((key, i) => {
      const began = keys[i - 1]?.t ?? -Infinity, left = Math.max(from, began), right = Math.min(to, key.t);
      if (right <= left) return;
      const through = i > 0 && (began < from || key.t > to);
      if (through) delete made.at(-1).pout;
      if (through && numbers && (path || key.ease !== "linear")) for (let t = left + 0.1; t < right - 0.02; t += 0.1) made.push({ t: round(t - from), v: value(t), ease: "linear" });
      made.push({ ...(key.t <= to && key), t: round(right - from), v: value(right), ease: through ? "linear" : key.ease });
      if (through) delete made.at(-1).pin;
    });
    if (made.at(-1).t < clip.duration) made.push({ t: clip.duration, v: value(to), ease: "linear" });
    return made;
  }

  // Keep only the part of a clip between two of its own seconds. A slow zoom goes on without a jump at the cut.
  function cut(clip, from, to) {
    clip.in = round(clip.in + played(clip, from));
    clip.duration = round(to - from);
    clip.keyframes = Object.fromEntries(Object.entries(clip.keyframes || {}).map(([name, keys]) => [name, keys.length ? cutKeys(clip, name, from, to) : keys]));
    shiftMasks(clip, from); // moving masks, shapes and tracked points have their own times
  }

  // Make a clip longer or shorter, and everything that moves in it slower or quicker
  function stretch(clip, by) {
    clip.duration = round(clip.duration * by);
    const later = (item) => {
      for (const key of item.keys || []) key.t = round(key.t * by);
      (item.items || []).forEach(later); // a group of shapes
    };
    const automated = [clip.keyframes, clip.props.move?.own?.keyframes, ...(clip.fx || []).map(({ keys }) => keys)].flatMap((channels) => Object.values(channels || {})), layers = clip.props.grade?.layers || [];
    [...(clip.props.masks || []), ...(clip.props.shapes || []), ...layers.map(({ mask }) => mask || {}), ...automated.map((keys) => ({ keys }))].forEach(later);
    for (const { samples = [] } of clip.props.tracks || []) for (const sample of samples) sample[0] = round(sample[0] * by);
  }

  function split(doc, id, at) {
    relay(doc, (list, gaps, riders, before) => {
      const i = indexIn(list, doc, id), shot = list[i], whole = shot.duration;
      if (!(at > SHORTEST && at < whole - SHORTEST)) throw new Error("the cut is outside the clip");
      const parts = withSound(doc, shot), group = parts.length > 1 ? `lg_${newId(doc)}` : null, made = new Map();
      for (const part of parts) {
        const rest = { ...structuredClone(part), id: newId(doc) };
        cut(rest, at, whole);
        cut(part, 0, at);
        if (group) rest.linkGroup = group;
        delete part.transitionOut;
        delete rest.transitionIn;
        doc.clips.push(rest);
        made.set(part, rest);
      }
      for (const all of [list, before]) all.splice(i + 1, 0, made.get(shot)); // the next one keeps its neighbour: this is the end of it
      for (const [part, rest] of made) if (part !== shot) riders.push({ clip: rest, host: made.get(shot), offset: 0 });
    });
  }

  function trim(doc, id, start, stop) {
    relay(doc, (list, gaps, riders) => {
      const shot = list[indexIn(list, doc, id)], last = Math.min(stop ?? shot.duration, shot.duration), length = last - start;
      if (!(start >= 0 && length >= SHORTEST)) throw new Error("nothing would be left of the clip");
      const parts = withSound(doc, shot);
      for (const part of parts) cut(part, start, last);
      for (const rider of riders) {
        if (rider.host !== shot || rider.offset < -0.05 || parts.includes(rider.clip)) continue;
        rider.cut = rider.offset + rider.clip.duration <= start + SHORTEST || rider.offset >= last - SHORTEST; // it lay on the part that is gone
        rider.offset = Math.max(0, Math.min(rider.offset, last) - start);
      }
    });
  }

  function transition(doc, ids, name, seconds) {
    if (!OVERLAPS[name] && name !== "fade" && name !== "none") throw new Error("this transition does not exist");
    relay(doc, (list, gaps) => {
      const places = ids.map((id) => indexIn(list, doc, id)).filter((i) => i > 0);
      if (!places.length) throw new Error("the first shot has nothing before it");
      for (const i of places) {
        const clip = list[i], length = round(Math.min(seconds, list[i - 1].duration / 2, clip.duration / 2));
        if (name !== "none" && !(length > 0)) throw new Error("a transition needs a length");
        delete clip.transitionIn;
        gaps.set(clip, OVERLAPS[name] ? -length : Math.max(0, gaps.get(clip)));
        if (OVERLAPS[name]) clip.transitionIn = { type: OVERLAPS[name], duration: length, studio: true };
        else if (name === "fade") clip.transitionIn = { type: "fade", duration: length / 2, studio: true };
      }
    });
  }

  // ---------- camera moves and speed curves ----------

  // Where the camera is at parts of the clip. x, y, shake and blur are parts of the picture's size, rotation is in degrees
  const MOVES = {
    "push in": [{ at: 0 }, { at: 1, scale: 1.25 }],
    "pull out": [{ at: 0, scale: 1.25 }, { at: 1 }],
    "crash zoom": [{ at: 0 }, { at: 0.35 }, { at: 0.5, scale: 1.6, ease: "ease-in-out" }, { at: 1, scale: 1.68 }],
    "pan left": [{ at: 0, x: -0.1 }, { at: 1, x: 0.1 }], // the camera turns to the left, so the picture goes to the right
    "pan right": [{ at: 0, x: 0.1 }, { at: 1, x: -0.1 }],
    "tilt up": [{ at: 0, y: -0.1 }, { at: 1, y: 0.1 }],
    "tilt down": [{ at: 0, y: 0.1 }, { at: 1, y: -0.1 }],
    drift: [{ at: 0, x: -0.025, rotation: -0.6 }, { at: 1, x: 0.025, rotation: 0.6, scale: 1.1 }],
    roll: [{ at: 0, rotation: -4 }, { at: 1, rotation: 4 }],
    handheld: [{ at: 0, shake: 0.011 }],
    impact: [{ at: 0, shake: 0.03 }, { at: 0.3 }],
    "focus in": [{ at: 0, blur: 0.02 }, { at: 0.35 }],
  };
  const SLOW_SHAKE = 1; // turns per second of the hand that holds the camera. The editor's own shake is a hit, with 8

  // The move for a frame of this size. The picture is scaled up just as far as it must be to fill the frame all the time.
  // `bars` is how much larger it would have to be to have no bars beside it
  function cameraFrames(name, strength, width, height, bars = 1) {
    const short = Math.min(width, height);
    const frames = MOVES[name].map(({ at, ease = "linear", scale = 1, x = 0, y = 0, rotation = 0, shake = 0, blur = 0 }) => (
      { at, ease, scale: 1 + (scale - 1) * strength, x: x * strength * width, y: y * strength * height, rotation: rotation * strength, shake: shake * strength * short, blur: blur * strength * short }));
    const fill = Math.max(1, ...frames.map(({ scale, x, y, rotation, shake, blur }) => {
      const angle = Math.abs(rotation) * Math.PI / 180 + shake * 0.0022, edge = 2 * (shake + 2 * blur); // how the editor draws a shake
      const wide = width + 2 * Math.abs(x) + edge, high = height + 2 * Math.abs(y) + edge;
      return Math.max((wide * Math.cos(angle) + high * Math.sin(angle)) / width, (high * Math.cos(angle) + wide * Math.sin(angle)) / height) * bars / scale;
    }));
    return frames.map((frame) => ({ ...frame, scale: frame.scale * fill }));
  }
  const REST = { scale: 1, x: 0, y: 0, rotation: 0, shake: 0, blur: 0 };
  const moved = (frames) => Object.keys(REST).filter((channel) => frames.some((frame) => Math.abs(frame[channel] - REST[channel]) > 1e-6));

  // How a clip moves by keyframes of its own. Those of "Follow subject" keep somebody in the picture: they are no movement to replace
  const motionOf = (clip) => ["scale", ...(clip.props.reframe === "follow" ? [] : ["x", "y"]), "rotation"].filter((channel) => clip.keyframes?.[channel]?.length);
  // What the size of a move depends on. An AI video has nearly the shape of the frame. A picture of quite another shape keeps its bars, or little would be left of it
  function viewOf(doc, clip) {
    const { width, height } = mediaOf(doc, clip) || {}, left = (...edges) => 100 - edges.reduce((sum, edge) => sum + Math.min(95, Math.max(0, +clip.props[edge] || 0)), 0); // as the editor draws it, also while a number is typed
    const shape = width * left("cropL", "cropR") / (height * left("cropT", "cropB")) / (doc.width / doc.height), bars = shape > 0 ? Math.max(shape, 1 / shape) : Infinity;
    return { width: doc.width, height: doc.height, bars: (clip.props.fit || "contain") === "contain" && bars < 1.15 ? Math.ceil(bars * 1e4 - 1e-6) / 1e4 : 1 };
  }
  const channelsOf = (move) => (move && Object.hasOwn(MOVES, move.name) ? moved(cameraFrames(move.name, 1, 100, 100)) : []); // the keyframes that a move has taken
  const framesIn = ({ width, height, bars }, { name, strength }) => cameraFrames(name, strength, width, height, bars);

  function stopCamera(clip) {
    const { move } = clip.props, keys = { ...clip.keyframes };
    if (!move) return;
    for (const channel of channelsOf(move)) delete keys[channel];
    clip.keyframes = { ...move.own?.keyframes, ...keys };
    if (move.name === "handheld") delete clip.props.shakeSpeed;
    if (move.own?.shakeSpeed != null) clip.props.shakeSpeed = move.own.shakeSpeed;
    delete clip.props.move;
  }
  // A move takes the place of the clip's own movement. That is kept in the move, for when the camera stops
  function moveCamera(doc, clip, name, strength) {
    if (name === "none" && !clip.props.move) for (const channel of motionOf(clip)) delete clip.keyframes[channel];
    stopCamera(clip);
    if (name === "none") return;
    const move = { name, strength, view: viewOf(doc, clip) }, frames = framesIn(move.view, move), channels = moved(frames), rest = { ...REST, ...clip.props }, own = { keyframes: {} };
    clip.keyframes = { ...clip.keyframes };
    for (const channel of new Set([...channels, ...motionOf(clip)])) {
      if (clip.keyframes[channel]) own.keyframes[channel] = clip.keyframes[channel];
      delete clip.keyframes[channel];
    }
    for (const channel of channels) {
      const value = (part) => (channel === "scale" ? rest.scale * part : rest[channel] + part * (channel === "x" || channel === "y" ? rest.scale : 1));
      clip.keyframes[channel] = frames.map((frame) => ({ t: round(frame.at * clip.duration), v: round(value(frame[channel])), ease: frame.ease }));
    }
    if (name === "handheld") {
      if (clip.props.shakeSpeed != null) own.shakeSpeed = clip.props.shakeSpeed;
      clip.props.shakeSpeed = SLOW_SHAKE;
    }
    clip.props.move = { ...move, own };
  }
  // "Follow subject" and "Centre" have put the clip somewhere else. A move that needs the place for itself ends there
  function reframed(clip) {
    const { move } = clip.props, { x, y } = clip.keyframes || {};
    if (!move) return;
    const { x: oldX, y: oldY, ...others } = move.own?.keyframes || {};
    clip.props.move = { ...move, own: { ...move.own, keyframes: others } };
    if (!channelsOf(move).some((channel) => channel === "x" || channel === "y")) return;
    stopCamera(clip);
    Object.assign(clip.keyframes, x && { x }, y && { y });
  }
  // The same move after the video got another size, or the clip another fit or crop. Its keyframes are converted, so a cut one and one that was changed by hand go on as they were
  function refitCamera(doc, clip) {
    const { move } = clip.props, now = move && viewOf(doc, clip), was = move?.view;
    if (!was || !Object.hasOwn(MOVES, move.name) || (was.width === now.width && was.height === now.height && was.bars === now.bars)) return;
    const [old] = framesIn(was, move), [next] = framesIn(now, move), short = Math.min(now.width, now.height) / Math.min(was.width, was.height);
    const by = { scale: next.scale / old.scale, x: now.width / was.width, y: now.height / was.height, shake: short, blur: short }, keys = { ...clip.keyframes };
    for (const channel of moved(framesIn(was, move))) {
      const rest = (channel === "scale" ? 0 : clip.props[channel]) || 0;
      if (by[channel] && keys[channel]) keys[channel] = keys[channel].map((key) => ({ ...key, v: round(rest + (key.v - rest) * by[channel]) }));
    }
    clip.keyframes = keys;
    clip.props.move = { ...move, view: now };
  }

  // How fast the clip runs at its parts. The mean is made 1, so that it keeps its length and shows the same part of its file
  const CURVES = {
    "speed up": [[0, 1], [1, 3]],
    "slow down": [[0, 3], [1, 1]],
    "slow middle": [[0, 3.5], [0.25, 3.5], [0.4, 1], [0.7, 1], [0.85, 3.5], [1, 3.5]],
    "fast middle": [[0, 1], [0.3, 1], [0.45, 3], [0.55, 3], [0.7, 1], [1, 1]],
  };
  function curveKeys(name, speed, duration) {
    const points = CURVES[name], mean = points.slice(1).reduce((sum, [at, v], i) => sum + (at - points[i][0]) * (v + points[i][1]) / 2, 0);
    return points.map(([at, v]) => ({ t: round(at * duration), v: round(speed * v / mean), ease: "linear" }));
  }
  function curveSpeed(doc, clip, name) {
    const whole = meanSpeed(clip);
    for (const part of withSound(doc, clip)) {
      const { speed: old, ...others } = part.keyframes || {}, { curve, ...props } = part.props;
      // A piece of a clip that was cut has a mean speed of its own, as has one with keys made by hand. It goes on showing the same part of its file
      const mean = old?.length ? whole : meanSpeed(part), made = name === "none" ? null : curveKeys(name, mean, part.duration);
      if (made?.some(({ v }) => v < 0.1 || v > 8)) throw new Error("this clip is too slow or too fast for a speed curve");
      part.keyframes = made ? { ...others, speed: made } : others;
      part.props = { ...props, ...(mean !== (props.speed ?? 1) && { speed: mean }), ...(made && { curve: name }) };
    }
  }

  function animate(doc, clip, frames) {
    stopCamera(clip);
    const size = { x: doc.width, y: doc.height };
    const kept = Object.entries(clip.keyframes || {}).filter(([name]) => !["scale", "x", "y", "opacity"].includes(name));
    clip.keyframes = Object.fromEntries(kept);
    for (const name of ["scale", "x", "y", "opacity"]) {
      if (frames.some((frame) => name in frame)) {
        clip.keyframes[name] = frames.map((frame) => ({ t: round(frame.at * clip.duration), v: round((frame[name] ?? (name === "scale" || name === "opacity" ? 1 : 0)) * (size[name] || 1)), ease: "linear" }));
      }
    }
  }

  // ---------- new things ----------

  function addMedia(doc, media) {
    const known = doc.media.find((item) => item.src === media.src);
    if (known) return known;
    const item = { folderId: null, ...media, id: `m_${newId(doc)}` };
    doc.media.push(item);
    return item;
  }

  // Put a new shot after the shot called `after`, or into the free place at `at`, or at the end
  function addShot(doc, media, { after = null, at = null, studio = null } = {}) {
    const item = addMedia(doc, media), list = row(doc), lane = list[0]?.track || "V1";
    const clip = { id: newId(doc), mediaId: item.id, kind: item.kind, track: lane, start: 0, in: 0, duration: item.duration || 5, name: studio?.prompt?.slice(0, 60) || item.name, props: { fit: "cover", ...(studio && { studio }) }, keyframes: {} };
    const next = list.find((shot) => shot.start > at + 0.05), before = list.findLast((shot) => shot.start <= at + 0.05);
    const hole = before ? round(end(before)) : 0;
    if (at !== null && !after && next && at >= hole - 1e-3 && next.start - hole > SHORTEST) {
      clip.start = hole;
      clip.duration = round(Math.min(clip.duration, next.start - hole));
      doc.clips.push(clip);
      return clip;
    }
    const above = doc.clips.find(({ id }) => id === after);
    if (above && !list.includes(above)) { // it goes on from a clip on a lane over the shots, which stay where they are
      Object.assign(clip, { track: above.track, start: round(end(above)) });
      if (covers(doc, clip) || isLocked(doc, clip)) clip.track = freeLane(doc, "video", clip.start, end(clip), above.track);
      doc.clips.push(clip);
      return clip;
    }
    const target = list.find((shot) => shot.id === after) || list.at(-1);
    clip.start = target ? round(end(target)) : 0;
    relay(doc, (clips, gaps, riders) => {
      if (target === clips.at(-1)) riders.splice(0, Infinity, ...riders.filter(({ host }) => host)); // voices can wait for their pictures there
      clips.splice(target ? clips.indexOf(target) + 1 : 0, 0, clip);
    });
    doc.clips.push(clip);
    settle(doc);
    return clip;
  }

  // ---------- takes: a shot keeps its earlier versions ----------

  // `clip.props.takes` = { list: [{ media, original, sound, studio, shift, dir, time, laid }], at, seen, sum, channels, since }.
  // `channels`: how many the first file had, whose sound lies on lanes of its own.
  // Second f of a take's file shows the moment dir * (f - shift) of the shot. dir is -1 for a better version of a copy that runs backwards.
  // `time`: how a take was left, `laid`: where the clips were then that are somewhere else now. That counts until the user changes the timing of
  // the clip (then `seen` is another one, and the change goes for all takes) or anything behind its start (then `sum` is).
  const timing = ({ in: from, duration, props: { speed, curve }, keyframes }) => structuredClone({ in: from, duration, speed, curve, keys: keyframes?.speed });
  const alike = (a, b) => { // the editor writes a speed of 1 into every clip that has none
    const [one, two] = [a, b].map(({ in: from, speed = 1, ...time } = {}) => JSON.stringify({ ...time, speed }));
    return one === two && Math.abs(a.in - b.in) < 2e-3;
  };
  function takesOf(clip) {
    const { list, at } = clip.props.takes || {};
    return Array.isArray(list) && list[at] && list.every((take) => typeof take?.media?.src === "string" && Number.isFinite(line(take).at)) ? clip.props.takes : null;
  }
  // The moment that a second of a take's file shows is dir * second + at. The file can be a copy that was turned around
  function line({ media: { reversed }, dir, shift }) {
    const way = dir === -1 ? -1 : 1;
    return reversed ? { dir: -way, at: way * (reversed.in + reversed.seconds - shift) } : { dir: way, at: 0 - way * shift };
  }
  const lowest = (take, from, seconds) => line(take).at + (line(take).dir > 0 ? from : -from - seconds); // the first moment that is seen in a part of the file
  const lowestNow = (clip, take) => lowest(take, clip.in, played(clip, clip.duration));
  // What a clip shows at this time, to see later whether it still does
  const shownNow = (doc, clip) => ({ src: mediaOf(doc, clip)?.src, in: clip.in, seconds: played(clip, clip.duration), time: timing(clip), low: lowestNow(clip, { shift: 0, ...takesOf(clip)?.list[clip.props.takes.at], media: mediaOf(doc, clip) || {} }) });
  const seenNow = (clip, take) => ({ ...timing(clip), in: lowestNow(clip, take) }); // the moments, not the seconds of the file: that can have been turned around
  // Where all clips are, but not the clip's own separated sound: that goes with its picture
  const places = (doc, own) => new Map(doc.clips.filter((clip) => clip === own || !withSound(doc, own).includes(clip))
    .map((clip) => [clip.id, JSON.stringify([clip.start, clip.duration, clip.in, clip.track, clip.transitionIn, clip.transitionOut, clip === own ? null : clip.keyframes])]));
  function sumBehind(doc, clip) {
    const at = places(doc, clip), text = doc.clips.filter((other) => at.has(other.id) && end(other) > clip.start).map(({ id }) => id + at.get(id)).sort().join();
    let sum = 0;
    for (let i = 0; i < text.length; i++) sum = (Math.imul(sum, 31) + text.charCodeAt(i)) | 0;
    return sum;
  }
  // The takes, with the shown one as it is now
  function noted(doc, clip) {
    const file = (part) => { const { id, folderId, ...media } = mediaOf(doc, part) || {}; return media; }, media = file(clip), own = withSound(doc, clip).find(({ mediaId }) => mediaId !== clip.mediaId);
    const sum = sumBehind(doc, clip), takes = structuredClone(takesOf(clip)) || { list: [{ shift: 0 }], at: 0 }, shown = takes.list[takes.at];
    Object.assign(shown, { media, original: media.reversed && doc.media.find((item) => item.id === media.reversed.of), studio: clip.props.studio, sound: own && file(own) });
    const seen = seenNow(clip, shown), timed = !takes.seen || !alike(seen, takes.seen);
    for (const take of takes.list) {
      if (timed) delete take.time;
      if (timed || takes.sum !== sum) delete take.laid;
    }
    Object.assign(shown, { time: timing(clip), laid: {} });
    const lie = soundsOf(doc, clip).map(({ props }) => props.audioChannel + 1);
    if (!Number.isInteger(takes.channels) && lie.length) takes.channels = Math.max(countOf(mediaOf(doc, clip), 2), ...lie);
    return Object.assign(takes, { seen, sum });
  }
  // The separated sound of a clip stays on its lanes with all that is done to it, and plays the file that is shown, as after the editor's own Replace.
  // A channel that the file does not have is silence there, and a file with a single channel is heard on both sides (timeline.js). Only channels that the first file did not have come and go
  const countOf = (media, unknown) => Math.min(media?.audioChannels ?? media?.channels ?? unknown, 8);
  const soundsOf = (doc, clip) => withSound(doc, clip).filter((other) => other !== clip && other.props.audioChannel != null);
  function soundFor(doc, clip, item, takes) {
    const { channels: base } = takes, count = countOf(item, base), channel = ({ props }) => props.audioChannel;
    if (base === 1) { // the only sound plays all channels of a file that has more
      for (const other of withSound(doc, clip)) if (other !== clip) if (count > 1) delete other.props.audioChannel; else other.props.audioChannel = 0;
      return;
    }
    const sounds = soundsOf(doc, clip), [first] = sounds, extra = sounds.filter((part) => channel(part) >= Math.max(base, count));
    doc.clips = doc.clips.filter((other) => !extra.includes(other));
    for (let ch = base; first && ch < count; ch++) {
      if (sounds.some((part) => channel(part) === ch)) continue;
      const { pan } = first.props, part = { ...structuredClone(first), id: newId(doc), props: { ...structuredClone(first.props), audioChannel: ch, pan: pan === [-1, 1][channel(first)] ? 0 : pan } };
      part.track = freeLane(doc, "audio", part.start, end(part));
      doc.clips.push(part);
    }
  }
  // After the editor has put another file into a clip or made the sounds of a new one
  function sides(doc, clip) {
    const { takes } = clip.props, sounds = soundsOf(doc, clip), [left, right] = [0, 1].map((ch) => sounds.find(({ props }) => props.audioChannel === ch)?.props), was = JSON.stringify(doc.clips);
    if (takes?.channels != null) soundFor(doc, clip, mediaOf(doc, clip), takes);
    else if (left?.pan === -1 && !right && countOf(mediaOf(doc, clip)) === 1) left.pan = 0; // the editor puts the only channel on the left
    else if (left?.pan === 0 && right?.pan === 1) left.pan = -1; // it was the only one
    return JSON.stringify(doc.clips) !== was;
  }
  // Put another file into a clip and let `time` say which part of it
  function swapFile(doc, clip, item, takes, at, time) {
    if (takes.channels != null) soundFor(doc, clip, item, takes);
    const take = takes.list[at], { laid } = take, parts = withSound(doc, clip).filter((other) => other !== clip), before = places(doc, clip);
    const heard = take.sound ? addMedia(doc, { ...take.sound, derivedFrom: item.id }) : item; // with less noise the sound has a file of its own
    const follow = () => {
      const { start, in: from, duration, props, keyframes } = clip;
      for (const part of parts) {
        const { speed, ...keys } = part.keyframes || {};
        Object.assign(part, { mediaId: heard.id, start, in: from, duration, keyframes: { ...keys, ...(keyframes?.speed && { speed: structuredClone(keyframes.speed) }) } });
        for (const key of ["speed", "curve"]) if (props[key] === undefined) delete part.props[key]; else part.props[key] = props[key];
      }
    };
    const change = () => {
      Object.assign(clip, { mediaId: item.id, kind: item.kind });
      time();
      follow();
    };
    if (laid) { // nobody has changed anything since this take was seen, so all of it can be as it was
      change();
      for (const [id, place] of Object.entries(laid)) {
        const other = doc.clips.find((one) => one.id === id);
        if (other) ["start", "duration", "in", "track", "transitionIn", "transitionOut", ...(other === clip ? [] : ["keyframes"])].forEach((key, i) => { if (place[i] == null) delete other[key]; else other[key] = structuredClone(place[i]); });
      }
      follow();
      if (row(doc).includes(clip)) settle(doc);
    } else if (row(doc).includes(clip)) relay(doc, change);
    else change();
    for (const part of parts) if (covers(doc, part, clip)) part.track = freeLane(doc, "audio", part.start, end(part));
    const now = places(doc, clip);
    for (const other of takes.list) if (other.laid) for (const [id, place] of before) if (place !== now.get(id)) other.laid[id] ??= JSON.parse(place);
    delete take.laid;
    clip.props.takes = { list: takes.list, at, seen: seenNow(clip, take), sum: sumBehind(doc, clip), ...(takes.channels != null && { channels: takes.channels }) };
  }
  // Show a take from a moment of the shot on, and end with it if it is shorter
  function begin(clip, item, take, low) {
    clip.in = 0;
    if (item.kind === "image") {
      take.shift = 0 - low; // it has no moments of its own, but the way back needs to know this one
      return;
    }
    const { dir, at } = line(take), need = played(clip, clip.duration), whole = item.duration || Infinity, [bottom, top] = dir > 0 ? [at, at + whole] : [at - whole, at];
    let from = Math.max(low, bottom);
    if (top - from < Math.min(0.5, need)) from = Math.max(bottom, top - need); // hardly anything is left there: its last part is better
    const to = Math.min(from + need, top);
    clip.in = round(Math.max(0, dir > 0 ? from - at : at - to));
    if (need - to + from > 1e-6) clip.duration = round(timeFor(clip, to - from));
  }

  function showTake(doc, id, at) {
    const clip = find(doc, id), take = takesOf(clip)?.list[at];
    if (!take) throw new Error("this take is gone");
    if (at === clip.props.takes.at) return clip;
    const takes = noted(doc, clip), next = takes.list[at], item = addMedia(doc, next.media), low = lowestNow(clip, takes.list[takes.at]);
    if (next.original && item.reversed) { // the way back to the file that it was turned around from
      const of = addMedia(doc, next.original).id;
      item.reversed = { ...item.reversed, of, ...(item.reversed.sound === item.reversed.of && { sound: of }) };
    }
    if (next.studio) clip.props.studio = next.studio;
    else delete clip.props.studio;
    swapFile(doc, clip, item, takes, at, () => {
      if (!(next.time?.duration > 0 && next.time.in >= 0)) return begin(clip, item, next, low);
      const { in: start, duration, keys, ...props } = next.time;
      for (const key of ["speed", "curve"]) if (props[key] === undefined) delete clip.props[key]; else clip.props[key] = props[key];
      const { speed, ...others } = clip.keyframes || {};
      if (clip.keyframes || keys) clip.keyframes = { ...others, ...(keys && { speed: keys }) };
      const wall = row(doc).includes(clip) ? Infinity : Math.min(...doc.clips.filter((other) => other !== clip && other.track === clip.track && other.start >= clip.start).map((other) => other.start));
      Object.assign(clip, { in: start, duration: Math.min(duration, Math.max(clip.duration, wall - clip.start)) });
    });
    return clip;
  }

  // Swap the file of a shot and keep its place, look and motion. A shorter file closes the gap. The old one stays as a take.
  // `was` is what the clip showed when the work began (shownNow). A new shot for a clip that is another one by now only becomes a take,
  // and a better version, which holds only that part, is not put in at all
  function replaceShot(doc, id, media, studio = null, was = null) {
    const clip = find(doc, id), lead = was ? clip.in - was.in : 0, src = mediaOf(doc, clip)?.src, had = takesOf(clip), last = had?.list[had.at];
    // The states of the clip that new versions took the place of, since the user has changed it: an order that began at one of them is not outdated
    const since = [...(last && had.at === had.list.length - 1 && last.media.src === src && alike(seenNow(clip, last), had.seen) ? had.since || [] : []), { src, time: timing(clip) }];
    if (was && !studio && (src !== was.src || lead < -0.05 || lead + played(clip, clip.duration) > was.seconds + 0.05)) {
      throw new Error("This clip was changed while the work ran, so it stays as it is. The result is in the list Generated.");
    }
    const takes = noted(doc, clip), { dir, at } = line(takes.list[takes.at]), low = lowestNow(clip, takes.list[takes.at]), take = { media, studio: studio || clip.props.studio, dir: 1, shift: 0 - low };
    if (was && studio && !since.some((state) => state.src === was.src && alike(state.time, was.time))) {
      take.shift = 0 - was.low;
      takes.list.push(take);
      clip.props.takes = takes;
      return clip;
    }
    if (!studio && was && media.kind !== "image") Object.assign(take, { dir, shift: 0 - dir * at - was.in });
    takes.list.push(take);
    if (studio) {
      clip.props.studio = studio;
      delete clip.props.curve;
      delete clip.keyframes?.speed; // made for the old shot, which was longer than the AI can make one
    }
    const item = addMedia(doc, media);
    swapFile(doc, clip, item, takes, takes.list.length - 1, () => begin(clip, item, take, low));
    clip.props.takes.since = since;
    return clip;
  }

  function addSound(doc, media, { start = 0, duration = null, name, props = {}, fade = 0 } = {}) {
    const item = addMedia(doc, media), length = round(Math.min(duration || Infinity, item.duration || 5));
    const clip = { id: newId(doc), mediaId: item.id, kind: "audio", track: freeLane(doc, "audio", start, start + length), start: round(start), in: 0, duration: length, name: name || item.name, props, keyframes: {} };
    if (fade) clip.transitionIn = clip.transitionOut = { type: "fade", duration: Math.min(fade, length / 2) };
    doc.clips.push(clip);
    return clip;
  }

  function addTitle(doc, { text, start, duration, animation, frames }) {
    const above = shots(doc)[0]?.track || "V1";
    const clip = {
      id: newId(doc), mediaId: null, kind: "text", track: freeLane(doc, "video", start, start + duration, above), start: round(start), in: 0, duration: round(duration), name: "Title",
      props: { text, font: "Inter", fontSize: round(doc.height * 0.08), color: "#ffffff", strokeWidth: round(doc.height / 300), y: round(doc.height * 0.34), boxW: round(doc.width * 0.94), boxH: round(doc.height * 0.4), ...(animation && { textAnim: animation }) },
      keyframes: {},
    };
    if (frames) animate(doc, clip, frames);
    doc.clips.push(clip);
    return clip;
  }

  // Everything of a finished video behind what is already there
  function addVideo(doc, made) {
    const blank = !doc.clips.length;
    if (blank) Object.assign(doc, { width: made.width, height: made.height, fps: made.fps });
    const at = Math.max(0, ...row(doc).map(end)), scale = Math.min(doc.width / made.width, doc.height / made.height);
    const media = new Map(made.media.map((item) => [item.id, addMedia(doc, item).id]));
    const lane = shots(doc)[0]?.track || "V1", placed = new Map();
    for (const clip of made.clips) {
      const start = round(clip.start + at);
      if (!placed.has(clip.track)) placed.set(clip.track, clip.track === "V1" ? lane : freeLane(doc, clip.track[0] === "V" ? "video" : "audio", at, Infinity, clip.track[0] === "V" ? lane : null));
      const props = { ...clip.props };
      if (!blank) for (const name of ["fontSize", "strokeWidth", "x", "y", "boxW", "boxH"]) if (typeof props[name] === "number") props[name] = round(props[name] * scale);
      doc.clips.push({ ...clip, id: newId(doc), mediaId: media.get(clip.mediaId) ?? null, track: placed.get(clip.track), start, props });
    }
  }

  // New lengths for the shots, such as from the beats of the music
  function setLengths(doc, lengths) {
    relay(doc, (list, gaps, riders) => {
      const before = new Map(list.map((clip) => [clip, clip.duration]));
      for (const clip of list) {
        const length = lengths[clip.id];
        if (length > SHORTEST) for (const part of withSound(doc, clip)) part.duration = round(Math.min(part.duration, length));
      }
      for (const { clip, host, offset, across } of riders.filter(({ across }) => !across)) { // a caption still ends with its shot, or before the next one comes in
        const shared = Math.min(0, gaps.get(list[list.indexOf(host) + 1]) || 0), into = offset + clip.duration > before.get(host) + shared + 0.05;
        const spare = host.duration + (into ? 0 : shared) - offset;
        if (!across && clip.kind === "text" && spare > SHORTEST && spare < clip.duration) stretch(clip, spare / clip.duration);
      }
    });
  }

  // ---------- by hand on the timeline ----------

  // The same clips once more. What was linked to one of them, or had it as its parent, now has its copy
  function copy(doc, clips) {
    const ids = new Map(), groups = new Map();
    const made = clips.map((clip) => {
      const twin = { ...structuredClone(clip), id: newId(doc) };
      delete twin.locked;
      doc.clips.push(twin);
      ids.set(clip.id, twin.id);
      return twin;
    });
    for (const twin of made) {
      for (const key of ["linkGroup", "group"]) if (twin[key]) {
        if (!groups.has(twin[key])) groups.set(twin[key], `lg_${newId(doc)}`);
        twin[key] = groups.get(twin[key]);
      }
      if (twin.linkedId) twin.linkedId = ids.get(twin.linkedId);
      if (twin.parent) twin.parent = ids.get(twin.parent) || doc.clips.find(({ id }) => id === twin.parent)?.id;
      for (const key of ["linkedId", "parent"]) if (!twin[key]) delete twin[key];
    }
    return made;
  }

  // Each lane of these clips becomes a free one, from the same lane on and in the same order
  function lift(doc, made) {
    const all = doc.clips, number = (id) => Number(id.slice(1)) || 0;
    doc.clips = all.filter((clip) => !made.includes(clip)); // they are no obstacle to each other
    for (const kind of ["video", "audio"]) {
      const own = made.filter((clip) => (clip.kind === "audio") === (kind === "audio")), used = [...new Set(own.map(({ track }) => track))].sort((a, b) => number(a) - number(b));
      let last = null;
      for (const [group, track] of used.map((id) => [own.filter((clip) => clip.track === id), id])) {
        const all = lanes(doc).filter((lane) => lane.kind === kind).map(({ id }) => id).sort((a, b) => number(a) - number(b));
        const below = all[Math.max(all.indexOf(track), all.indexOf(last) + 1) - 1] || null;
        last = laneFor(doc, kind, group, below);
        for (const clip of group) clip.track = last;
      }
    }
    doc.clips = all;
  }

  // Copies of clips, the first of them at `at`
  function paste(doc, clips, at) {
    const made = copy(doc, clips), shift = at - Math.min(...clips.map(({ start }) => start));
    for (const clip of made) clip.start = round(clip.start + shift);
    lift(doc, made);
    for (const track of new Set(made.map((clip) => clip.track))) settle(doc, made.filter((clip) => clip.track === track && isPicture(clip)).sort((a, b) => a.start - b.start));
    return made;
  }

  // Shots are repeated right behind themselves, and the others make room. Everything else goes to the next free place
  function duplicate(doc, ids) {
    const clips = ids.map((id) => find(doc, id)).sort((a, b) => a.start - b.start), chosen = row(doc).filter((clip) => clips.includes(clip) && isPicture(clip));
    if (!chosen.length) return paste(doc, clips, Math.max(...clips.map(end)));
    let made;
    relay(doc, (list, gaps, riders) => {
      made = copy(doc, clips);
      const twin = (clip) => made[clips.indexOf(clip)];
      list.splice(list.indexOf(chosen.at(-1)) + 1, 0, ...chosen.map(twin));
      chosen.forEach((clip, i) => {
        if (i) gaps.set(twin(clip), Math.min(0, gaps.get(clip))); // a transition between them is repeated too
        else if (twin(clip).transitionIn?.studio) delete twin(clip).transitionIn;
      });
      for (const clip of clips) {
        if (chosen.includes(clip)) continue;
        const host = chosen.findLast((shot) => shot.start <= clip.start + 0.05) || chosen[0];
        riders.push({ clip: twin(clip), host: twin(host), offset: clip.start - host.start });
      }
    });
    return made;
  }

  // Stop the picture of a shot at one of its own seconds: a still with the same look goes in there
  function freeze(doc, id, at, media, seconds = 2) {
    split(doc, id, at);
    const shot = find(doc, id), still = { ...structuredClone(shot), id: newId(doc), mediaId: addMedia(doc, media).id, kind: "image", in: 0, duration: seconds, keyframes: {} };
    for (const key of ["linkGroup", "linkedId", "transitionIn", "transitionOut"]) delete still[key];
    for (const [name, keys] of Object.entries(shot.keyframes || {})) if (typeof keys[0]?.v === "number") still.props[name] = round(kfChannel(shot, name, shot.duration));
    Object.assign(still.props, { speed: 1 });
    for (const key of ["move", "curve", "takes"]) delete still.props[key];
    relay(doc, (list) => list.splice(list.indexOf(shot) + 1, 0, still));
    doc.clips.push(still);
    settle(doc);
    return still;
  }

  // What a clip was made from, if it plays a copy that runs backwards and the original is still in the project
  function forwards(doc, clip) {
    const from = mediaOf(doc, clip)?.reversed;
    return from && doc.media.some(({ id }) => id === from.of) ? from : null;
  }

  // Turn a clip and its sound around. `copy` is the file that runs backwards; without it the clip goes back to its original.
  // A copy holds `seconds` of the original from `in` on, last moment first, so the way there and the way back are the same sum. `asked` is the length it was made for
  function reverse(doc, id, copy = null, asked = copy?.reversed.seconds) {
    const clip = find(doc, id), parts = withSound(doc, clip), file = mediaOf(doc, clip), length = clip.duration, from = copy ? copy.reversed : forwards(doc, clip);
    const stop = clip.in + played(clip, length), start = from && from.in + from.seconds - stop;
    if (!(start > -0.05) || (copy && (from.of !== clip.mediaId || clip.in < from.in - 2e-3 || stop > from.in + asked + 2e-3 || (parts.find(({ kind }) => kind === "audio")?.mediaId ?? from.sound) !== from.sound))) throw new Error("This clip was changed while the work ran, so it stays as it is.");
    const item = copy && addMedia(doc, { ...copy, folderId: file.folderId ?? null, ...(file.license && { license: file.license }) });
    const sound = !copy && doc.media.some((other) => other.id === from.sound) ? from.sound : from.of;
    // an ease describes the way to a key, so backwards it goes to the key before: the last one with the same value
    const following = (keys, i, names) => names.filter((name) => keys[i][name] != null).map((name) => keys.slice(i + 1).find((key) => key[name] != null)).filter(Boolean);
    const turn = (keys, names = ["v"]) => keys.map(({ ease, ...key }, i) => {
      const next = following(keys, i, names)[0]?.ease;
      return { ...key, t: round(length - key.t), ...(next && { ease: { "ease-in": "ease-out", "ease-out": "ease-in" }[next] || next }) };
    }).reverse();
    for (const part of parts) {
      part.mediaId = item ? item.id : part === clip ? from.of : sound;
      part.in = round(Math.max(0, start));
      // what belongs to moments of the film turns around with it; zooms, fades and volume stay where they are on the timeline
      const { move } = part.props, turned = (keys, names) => ({ ...keys, ...Object.fromEntries(names.filter((name) => keys?.[name]).map((name) => [name, turn(keys[name])])) });
      const follow = clip.props.reframe === "follow" ? ["x", "y"] : [], held = channelsOf(move); // a camera move stays too, and holds what it replaced
      if (part.keyframes) part.keyframes = turned(part.keyframes, ["speed", ...follow.filter((name) => !held.includes(name))]);
      if (move?.own) part.props = { ...part.props, move: { ...move, own: { ...move.own, keyframes: turned(move.own.keyframes, follow) } } };
      const curve = { "speed up": "slow down", "slow down": "speed up" }[part.props.curve];
      if (curve) part.props = { ...part.props, curve };
    }
    const { masks, grade, tracks } = clip.props, mask = (old) => { // a new one each time: the halves of a cut can share it
      if (!old?.keys) return old;
      const torn = old.keys.some((_, i) => new Set(following(old.keys, i, KEYED).map(({ ease = "ease-in-out" }) => ease)).size > 1); // its values would need different ones there
      return { ...old, keys: turn((torn ? straighten(old) : old).keys, KEYED) };
    };
    clip.props = { ...clip.props, ...(masks && { masks: masks.map(mask) }), ...(grade?.layers && { grade: { ...grade, layers: grade.layers.map((layer) => (layer.mask ? { ...layer, mask: mask(layer.mask) } : layer)) } }),
      ...(tracks && { tracks: tracks.map((point) => ({ ...point, samples: point.samples.map(([t, ...rest]) => [round(length - t), ...rest]).reverse() })) }) };
  }

  // Close the hole at a time on a lane: what comes behind it there moves up. When shots move, so does everything that begins behind the hole
  function closeHole(doc, track, at) {
    const on = doc.clips.filter((clip) => clip.track === track).sort((a, b) => a.start - b.start), next = on.find((clip) => clip.start > at);
    if (!next || on.some((clip) => clip.start <= at && end(clip) > at)) throw new Error("there is no gap at this place");
    const list = row(doc), shot = list.find((clip) => withSound(doc, clip).includes(next)), from = Math.max(0, ...on.filter((clip) => clip.start <= at).map(end)), by = next.start - from;
    if (shot && shot !== next) return closeHole(doc, shot.track, at); // the sound of a shot goes where the shot goes
    if (shot) return relay(doc, (_, gaps, riders) => {
      gaps.set(shot === list[0] ? null : shot, 0);
      const early = ({ host, offset }) => host === shot && offset < -0.05; // it begins in the hole: it stays, or begins with the shot that it reaches
      riders.splice(0, Infinity, ...riders.filter((rider) => !early(rider) || end(rider.clip) > shot.start + 0.05));
      for (const rider of riders.filter(early)) rider.offset = 0;
      for (const clip of doc.clips) if (clip.start > next.start - 1e-3 && !list.includes(clip) && !riders.some((rider) => rider.clip === clip)) riders.push({ clip, host: shot, offset: clip.start - shot.start, alone: !covers(doc, clip) });
    });
    for (const clip of new Set(on.filter((clip) => clip.start >= next.start).flatMap((clip) => withSound(doc, clip)))) put(clip, "start", clip.start - by);
  }

  // Take shots out by hand and let what comes behind them move up by their length. What lies on them stays, but not their captions
  function ripple(doc, ids) {
    const out = row(doc).filter(({ id }) => ids.includes(id));
    doc.clips = doc.clips.filter((clip) => out.includes(clip) || !ids.includes(clip.id));
    relay(doc, (list, gaps, riders) => {
      for (const shot of out) {
        const i = list.indexOf(shot), next = list[i + 1], gap = gaps.get(i ? shot : null), room = Math.max(0, gap), more = next ? Math.max(0, gaps.get(next)) : 0;
        for (const rider of riders) {
          rider.wide = false; // the order stays
          if (rider.host === shot && rider.clip.props.caption && rider.offset > -0.06) rider.cut = true;
          else if (rider.host === shot) Object.assign(rider, { host: next || null, offset: rider.offset + gap - (next ? room + more : 0) }); // stays where it is
          else if (!next && !rider.host) rider.offset += room;
        }
        list.splice(i, 1);
        if (next && gaps.get(next) < 0) delete next.transitionIn; // it blended with a shot that is gone
        if (next) gaps.set(i ? next : null, room + more); // older gaps stay
      }
    });
  }

  // Shots go, in their order, before the shot called `before`, or to the end of the row. An empty hole in front of them stays where it is; one with a title on black in it goes along
  function insert(doc, ids, before = null) {
    relay(doc, (list, gaps, riders) => {
      const moved = list.filter(({ id }) => ids.includes(id)), first = list[0], place = before ? indexIn(list, doc, before) : list.length;
      const stay = list.slice(0, place).findLastIndex((clip) => !moved.includes(clip)), still = moved.some((clip) => list.indexOf(clip) > place) ? [] : list.slice(stay + 1, place); // right in front of the place already
      for (const clip of moved) {
        const i = list.indexOf(clip), next = list.slice(i).find((other) => !moved.includes(other)), hole = gaps.get(clip);
        if (hole > 0 && !still.includes(clip) && !riders.some(({ host, offset }) => host === clip && offset < -0.05)) {
          gaps.set(clip, 0);
          if (gaps.get(next) < 0) delete next.transitionIn; // it blended with the one that goes away
          if (next) gaps.set(next, Math.max(0, gaps.get(next)) + hole);
        }
        list.splice(i, 1);
      }
      list.splice(before ? indexIn(list, doc, before) : list.length, 0, ...moved);
      if (list[0] !== first) gaps.set(null, gaps.get(null) + Math.max(0, gaps.get(list[0]))); // the hole behind the first shot, which went away, or the one with a title that goes along
    });
  }

  // ---------- the assistant's edits ----------

  const music = (doc) => doc.clips.filter((clip) => clip.kind === "audio" && !clip.props.studio?.voice && !clip.linkGroup);

  const EDITS = {
    remove: (doc, { ids }) => relay(doc, (list) => { for (const id of new Set(ids)) list.splice(indexIn(list, doc, id), 1); }),
    order: (doc, { ids }) => relay(doc, (list) => {
      const wanted = ids.map((id) => find(doc, id));
      const sorted = list.filter(isPicture).sort((a, b) => (wanted.indexOf(a) + 1 || 1e6) - (wanted.indexOf(b) + 1 || 1e6));
      list.forEach((clip, i) => { if (isPicture(clip)) list[i] = sorted.shift(); }); // title cards keep their places
    }),
    move(doc, { ids: [id], to }) {
      const list = row(doc), target = indexIn(list, doc, to), next = list[indexIn(list, doc, id) < target ? target + 1 : target];
      if (id !== to) insert(doc, [id], next?.id);
    },
    trim: (doc, { ids: [id], start, end: stop }) => trim(doc, id, start, stop),
    split: (doc, { ids: [id], at }) => split(doc, id, at),
    speed: (doc, { ids, value }) => relay(doc, () => {
      if (!(value >= 0.25 && value <= 4)) throw new Error("the speed must be between 0.25 and 4");
      const clips = ids.map((id) => find(doc, id)).filter((clip) => clip.mediaId); // a composition always runs at its own speed
      if (!clips.length) throw new Error("only videos can be faster or slower");
      const all = new Map(clips.flatMap((clip) => {
        const parts = withSound(doc, clip), mean = meanSpeed(parts.find(({ kind }) => kind === "video") || clip); // of the picture, or its sound could get another length
        return parts.map((part) => [part, (part.props.curve ? mean : part.props.speed || 1) / value]);
      }));
      for (const [part, by] of all) {
        const shown = played(part, part.duration);
        part.props.speed = value;
        stretch(part, by);
        for (const key of part.keyframes?.speed || []) key.v = round(key.v / by);
        if (Math.abs(played(part, part.duration) - shown) > 0.01) part.duration = round(timeFor(part, shown)); // nothing runs faster than 8x or slower than 0.1x
      }
    }),
    transition: (doc, { ids, name, seconds }) => transition(doc, ids, name, seconds),
    look: (doc, { ids, name }) => { for (const id of ids) Object.assign(find(doc, id).props, { filterPreset: name, brightness: 100, contrast: 100, saturation: 100, temperature: 0 }); },
    animate: (doc, { ids, frames }) => { for (const id of ids) animate(doc, find(doc, id), frames); },
    camera(doc, { ids, name, strength = 1 }) {
      if (name !== "none" && !Object.hasOwn(MOVES, name)) throw new Error("the camera cannot do that");
      for (const id of ids) moveCamera(doc, find(doc, id), name, strength);
    },
    curve(doc, { ids, name }) {
      if (name !== "none" && !Object.hasOwn(CURVES, name)) throw new Error("this speed curve does not exist");
      const films = ids.map((id) => find(doc, id)).filter(({ kind }) => kind === "video");
      if (!films.length) throw new Error("only videos can be faster or slower");
      for (const film of films) curveSpeed(doc, film, name);
    },
    volume: (doc, { ids, value }) => {
      for (const id of ids) {
        const parts = withSound(doc, find(doc, id));
        for (const part of parts.length > 1 ? parts.filter((other) => other.kind === "audio") : parts) part.props.volume = value;
      }
      settle(doc);
    },
    music_volume(doc, { value }) {
      if (!music(doc).length) throw new Error("there is no music");
      for (const clip of music(doc)) clip.props.volume = value;
    },
    title(doc, { over, ...edit }) {
      if (over) edit.start = find(doc, over).start; // the caption of a shot, wherever that is now
      if (!(edit.start >= 0 && edit.duration > 0 && StudioOps.end(edit) < Infinity)) throw new Error("the time of the title is wrong");
      addTitle(doc, edit);
    },
    remove_titles(doc) {
      // the time of a card with a voice or a picture on it stays, or two voices would speak at once
      const carries = (card) => doc.clips.some((clip) => clip.kind !== "text" && clip.start >= card.start - 0.05 && end(clip) <= end(card) + 0.05);
      const cards = row(doc).filter((clip) => clip.kind === "text" && !carries(clip)).map(({ id }) => id);
      if (cards.length) EDITS.remove(doc, { ids: cards });
      doc.clips = doc.clips.filter((clip) => clip.kind !== "text");
    },
  };

  // One change on a copy of the project. It must leave alone what is locked
  function attempt(doc, change) {
    const draft = structuredClone(doc);
    change(draft);
    const now = new Map(draft.clips.map((clip) => [clip.id, clip])), was = new Set(doc.clips.map(({ id }) => id));
    if (doc.clips.some((clip) => isLocked(doc, clip) && JSON.stringify(now.get(clip.id)) !== JSON.stringify(clip)) || draft.clips.some((clip) => !was.has(clip.id) && doc.lockedTracks?.includes(clip.track))) throw new Error("it would change a locked clip or lane");
    return draft;
  }

  // Make each edit that works. Returns the new project and notes about the ones that did not.
  function apply(doc, edits) {
    const notes = [];
    for (const edit of edits) {
      try {
        doc = attempt(doc, (draft) => EDITS[edit.op](draft, edit));
      } catch (error) {
        notes.push(`Skipped ${String(edit.op).replace("_", " ")}: ${error.message}.`);
      }
    }
    return { doc, notes };
  }

  // What the assistant gets to know about the project
  function describe(doc, selected = [], at = 0) {
    const list = shots(doc), name = (clip) => (mediaOf(doc, clip)?.name || clip.name || "").slice(0, 80);
    return {
      width: doc.width, height: doc.height, at,
      shots: list.map((clip, i) => ({
        id: clip.id, start: clip.start, duration: clip.duration, name: name(clip), prompt: (clip.props.studio?.prompt || "").slice(0, 1500),
        joined: i > 0 && clip.start < end(list[i - 1]) - 1e-3, selected: selected.includes(clip.id),
      })),
      titles: doc.clips.filter((clip) => clip.kind === "text" && !clip.props.caption).map((clip) => ({ text: String(clip.props.text || "").slice(0, 80), start: clip.start, duration: clip.duration })),
      sounds: doc.clips.filter((clip) => clip.kind === "audio" && !clip.linkGroup).map((clip) => ({ name: name(clip), start: clip.start, duration: clip.duration })),
    };
  }

  return { EDITS, OVERLAPS, MOVES, CURVES, SLOW_SHAKE, cameraFrames, motionOf, refitCamera, reframed, meanSpeed, shots, row, music, isLocked, withSound, sides, describe, apply, attempt, paste, lift, duplicate, freeze, forwards, reverse, closeHole, insert, ripple, addShot, replaceShot, shownNow, takesOf, showTake, addSound, addTitle, addVideo, setLengths, freeLane, end };
})();

if (typeof module === "object") module.exports = StudioOps;
