// Plain words for what the factory calls things, and how numbers are written.

export const cap = (t) => (t ? t[0].toUpperCase() + t.slice(1) : "");
export const many = (n, one, more = one + "s") => `${n.toLocaleString("en-US")} ${n === 1 ? one : more}`;
export const dot = (t) => (t && !/[.!?…]$/.test(t.trim()) ? t.trim() + "." : t || "");

export function length(seconds) {
  if (seconds === null || seconds === undefined) return "";
  const n = Math.round(seconds);
  if (n < 90) return `${n} s`;
  if (n < 5400) return `${Math.round(n / 60)} min`;
  return `${(n / 3600).toFixed(1)} h`;
}

export const clock = (t) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;

export function ago(at, now = Date.now() / 1000) {
  if (!at) return "";
  const d = Math.max(0, now - at);
  if (d < 45) return "just now";
  if (d < 5400) return many(Math.max(1, Math.round(d / 60)), "minute") + " ago";
  if (d < 129600) return many(Math.round(d / 3600), "hour") + " ago";
  return new Date(at * 1000).toLocaleDateString("en-US", { month: "short", day: "numeric", year: d > 2e7 ? "numeric" : undefined });
}

export const timeOfDay = (at) => new Date(at * 1000).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });

/** Micro-dollars. Small costs keep the digits that make them more than zero. */
export function money(micros) {
  if (micros === null || micros === undefined) return null;
  const usd = micros / 1e6;
  const digits = usd !== 0 && Math.abs(usd) < 0.1 ? 4 : 2;
  return usd.toLocaleString("en-US", { style: "currency", currency: "USD", minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export const size = (bytes) => (bytes >= 1e9 ? `${(bytes / 1e9).toFixed(bytes >= 1e10 ? 0 : 1)} GB` : `${Math.round(bytes / 1e6)} MB`);

export const STAGE = {
  ingest: "Copying the file in", prepare: "Getting ready", transcribe: "Listening", analyse: "Watching", select: "Choosing moments",
  plan: "Planning the edit", render: "Making the video", qa: "Checking it", package: "Writing the words",
};

export const JOB = { ingest: "Bringing a file in", source: "Finding clips", clip: "Making a clip", package: "Writing the words for the post" };

export const PERMISSION = {
  owned: ["Ours", "We made it, so we may use it."],
  public_domain: ["Public domain", "Nobody owns it."],
  commercial_authorized: ["May earn money", "The owner allows clips that earn money, on their terms."],
  campaign_conditional: ["Only in a campaign", "Allowed while the owner's campaign runs, on its terms."],
  noncommercial_only: ["No money allowed", "Clips are allowed only when nobody earns from them."],
  direct_permission_required: ["Ask the owner", "Nothing is allowed until the owner says yes to us."],
  unclear: ["Not clear", "The owner's terms do not answer the question, so it counts as no."],
  prohibited: ["Not allowed", "The owner said no."],
};

export const REASON = {
  selection: "Not a moment worth watching", framing: "The picture is framed badly", captions: "The captions are wrong", context: "It misleads or needs context",
  audio: "The sound is bad", rights: "We may not use this", taste: "Just not good", other: "Something else",
};

export const VERDICT = { pass: "Passed the check", human_review: "The check was not sure", revise: "Needs a repair", reject: "Failed the check" };

export const CHECK = {
  "captions.burned": "Captions are in the picture", "captions.contrast": "Captions stand out", "captions.drift": "Captions keep time", "captions.over_face": "Captions keep off faces",
  "captions.over_text": "Captions keep off other text", "captions.safe_area": "Captions stay clear of the app's buttons", "captions.speed": "Captions can be read in time", "captions.text": "Captions say what is said",
  "captions.timing": "Captions land on the word", "framing.content_cut": "Shared screen is not cut off", "framing.face_cut": "Faces are not cut off", "framing.headroom": "Room above heads", "framing.jitter": "Camera is steady",
  "framing.speaker_visible": "Whoever speaks is seen", "integrity.campaign": "Campaign rules", "integrity.disclosure": "Ad label", "integrity.duplicate": "Not made before", "integrity.flags": "Nothing risky was flagged",
  "integrity.forbidden_topics": "No forbidden topic", "integrity.rights": "Permission", "narrative.word_edges": "Starts and ends on whole words", "technical.audio_matches": "Sound matches the original",
  "technical.av_sync": "Sound and picture together", "technical.bitrate": "Enough data for the picture", "technical.black": "No black frames", "technical.clipping": "Sound is not distorted", "technical.decodes": "File plays to the end",
  "technical.dropouts": "No holes in the sound", "technical.duration": "Length fits the platform", "technical.file_size": "File size fits", "technical.format": "File format fits", "technical.fps": "Frame rate fits",
  "technical.frozen": "Picture never freezes", "technical.long_silence": "No long silence", "technical.loudness": "Loudness", "technical.picture_matches": "Picture matches the original", "technical.repeated_frames": "Motion is smooth",
  "technical.same_file": "This exact file was checked", "technical.sharpness": "Sharp picture", "technical.size": "Picture size fits", "technical.stream_lengths": "Sound and picture end together", "technical.true_peak": "Loudest point is safe",
  "technical.upscale": "Not zoomed in too far",
  "narrative.start": "Starts on a whole sentence", "narrative.end": "Ends on a whole sentence", "narrative.opening": "A stranger can follow the first line", "narrative.payoff": "The promise is kept",
  "narrative.removed_words": "Words taken out change nothing", "narrative.context": "Says what was meant",
};
/** The same checks when they did not pass, so that a heading never says the opposite of what was found. */
const WRONG = {
  "captions.burned": "Captions are missing in the picture", "captions.contrast": "Captions are hard to see", "captions.drift": "Captions drift away from the sound", "captions.over_face": "Captions cover a face",
  "captions.over_text": "Captions cover other text", "captions.safe_area": "Captions sit under the app's buttons", "captions.speed": "Captions go by fast", "captions.text": "Captions differ from what is said",
  "captions.timing": "Captions are early or late", "framing.content_cut": "Shared screen is cut off", "framing.face_cut": "A face is cut off", "framing.headroom": "Faces sit too high or too low", "framing.jitter": "The camera shakes",
  "framing.speaker_visible": "Whoever speaks is out of the picture", "integrity.campaign": "Breaks a campaign rule", "integrity.disclosure": "The ad label is missing or too short", "integrity.duplicate": "This was made before", "integrity.flags": "Something risky was flagged",
  "integrity.forbidden_topics": "A forbidden topic comes up", "integrity.rights": "The permission does not hold", "narrative.word_edges": "A word is cut off", "technical.audio_matches": "The sound is not the original's",
  "technical.av_sync": "Sound and picture are apart", "technical.bitrate": "The file is heavier than it should be", "technical.black": "There is a black frame", "technical.clipping": "The sound is distorted", "technical.decodes": "The file is broken",
  "technical.dropouts": "There is a hole in the sound", "technical.duration": "The length does not fit the platform", "technical.file_size": "The file is too big", "technical.format": "The file format does not fit", "technical.fps": "The frame rate does not fit",
  "technical.frozen": "The picture freezes", "technical.long_silence": "There is a long silence", "technical.loudness": "Too loud or too quiet", "technical.picture_matches": "The picture is not the original's", "technical.repeated_frames": "The motion stutters",
  "technical.same_file": "Another file was checked", "technical.sharpness": "The picture is blurred", "technical.size": "The picture size does not fit", "technical.stream_lengths": "Sound and picture end apart", "technical.true_peak": "The loudest point is too loud",
  "technical.upscale": "Zoomed in far", "narrative.start": "Starts in the middle of a sentence", "narrative.end": "Ends in the middle of a sentence", "narrative.opening": "A stranger cannot follow the first line", "narrative.payoff": "The promise is not kept",
  "narrative.removed_words": "Words taken out change what is said", "narrative.context": "What comes around it says otherwise",
};
export const wrong = (name) => WRONG[name] || `Not right: ${check(name)}`;
const pct = (v) => `${Math.round(100 * v)}%`;
const sec = (ms) => `${(Math.abs(ms) / 1000).toFixed(Math.abs(ms) < 95 ? 2 : 1)} seconds`;
const word = (d) => /["'“]([^"'”]+)["'”]/.exec(d || "")?.[1];
const long = (v) => `${Number(v).toFixed(1)} seconds`;
/** What a finding means to someone who watches. The checker's own words and numbers stay one click away. */
const MEANS = {
  "captions.text": (v, d) => {
    const [, n, all] = /(\d+) of (\d+) words/.exec(d) || [], pair = [...d.matchAll(/shown "([^"]*)", heard "([^"]*)"/g)].find((m) => m[1] && m[2]);
    return `${n ? `${n} of ${all} words are not what a second listen heard` : "Some words are not what a second listen heard"}${pair ? `. It shows “${pair[1]}” where “${pair[2]}” may have been said` : ""}`;
  },
  "captions.speed": () => "In the fastest place there is hardly time to read along",
  "captions.timing": (v, d) => `The words come ${sec(v)} too ${/late/.test(d) ? "late" : "early"}`, "captions.drift": (v) => `By the end the words are ${sec(v)} away from the sound`,
  "captions.burned": () => "In some places the words are not in the picture", "captions.contrast": (v, d) => (word(d) ? `“${word(d)}” is the hardest one to see` : "Some words are hard to see against the picture"),
  "captions.safe_area": () => "Some letters sit where the app puts its own buttons", "captions.over_face": (v) => `Letters cover ${pct(v)} of a face`, "captions.over_text": () => "Captions lie on top of other writing",
  "framing.content_cut": (v) => `${pct(v)} of what is on the shared screen is outside the picture`, "framing.face_cut": (v) => `A face is cut off by the edge for ${long(v)}`, "framing.headroom": (v) => `A face sits too high or too low for ${pct(v)} of the time`,
  "framing.jitter": () => "The picture trembles", "framing.speaker_visible": (v) => `For ${pct(v)} of the time you hear someone you cannot see`,
  "technical.av_sync": (v) => `Lips and sound are ${sec(v)} apart`, "technical.black": (v) => `The picture is black for ${long(v)}`, "technical.clipping": () => "Loud places sound harsh", "technical.dropouts": (v) => `The sound is gone for ${long(v)}`,
  "technical.duration": (v) => `It is ${long(v)} long`, "technical.frozen": (v) => `The picture stands still for ${long(v)}`, "technical.long_silence": (v) => `Nothing is heard for ${long(v)}`, "technical.loudness": (v, d) => `It is ${parseFloat(d) > parseFloat(/target is (-?\d+)/.exec(d)?.[1] ?? -14) ? "louder" : "quieter"} than other videos in the app`,
  "technical.sharpness": () => "Fine detail got lost", "technical.upscale": (v) => `The original is blown up ${Number(v).toFixed(1)} times here, so it looks soft`, "technical.repeated_frames": () => "Movement is not smooth", "technical.bitrate": () => "The file is heavier than it needs to be",
  "technical.file_size": (v) => `The file has ${Math.round(v)} MB, which is too much to post`, "technical.picture_matches": () => "Parts of the picture are not from the original", "technical.audio_matches": () => "Parts of the sound are not from the original",
  "technical.true_peak": () => "The loudest place may crackle on some phones", "technical.stream_lengths": () => "One of sound and picture stops before the other", "technical.decodes": () => "The file does not play to the end",
  "technical.format": () => "The app may not take this kind of file", "technical.size": () => "The picture does not have the shape a phone shows", "technical.fps": () => "The movement may look wrong in the app", "technical.same_file": () => "The video was changed after it was made",
  "narrative.word_edges": (v, d) => (word(d) ? `The cut goes through the word “${word(d)}”` : "A cut goes through a word"), "integrity.duplicate": (v) => `${pct(v)} of it is already in another clip`,
};
export const means = (c) => {
  try { return MEANS[c.name]?.(c.value, c.detail || "") || c.detail || ""; } catch { return c.detail || ""; }
};
/** What a person can do about it here. */
const HELP = { captions: "Try another look under Change.", framing: "Try another look under Change, or say no.", technical: "Make it again, or say no.", narrative: "Move the start or the end under Change." };
const HELPS = { "captions.text": "If the caption is wrong, correct the word under Change.", "narrative.removed_words": "Say no if it now means something else.", "narrative.context": "Make it longer at that end, or say no.", "narrative.opening": "Move the start under Change, or say no.",
  "technical.duration": "Make it longer or shorter under Change.", "technical.long_silence": "", "technical.bitrate": "", "technical.upscale": "Look at it and decide. The original has no more detail.", "technical.clipping": "Listen to it and decide." };
export const helps = (c) => HELPS[c.name] ?? HELP[c.name.split(".")[0]] ?? c.fix ?? "";
/** The checker's own line, without the name of its speech engine. */
export const plain = (detail) => (detail || "").replace(/\S+:\S+ hears/g, "the checker hears");
export const check = (name) => CHECK[name] || cap(name.split(".").pop().replaceAll("_", " "));

export const PLATFORM = { youtube: "YouTube", tiktok: "TikTok", instagram: "Instagram", facebook: "Facebook", x: "X", snapchat: "Snapchat" };
export const platform = (p) => PLATFORM[p] || cap(p || "");
export const style = (id) => ({ podcast_clean: "Clean podcast", classroom_cards: "Classroom cards", gaming_stack: "Gaming stack", kinetic_bold: "Kinetic bold", documentary_subtle: "Documentary subtle", auto: "Chosen by the factory" })[id] || cap((id || "").replaceAll("_", " "));

/** What was asked for when a clip was changed, as a list of plain phrases. */
export function asked(changes, before = null) {
  const out = [], c = changes || {};
  if (c.style) out.push(`look “${style(c.style)}”`);
  if (c.start !== undefined && c.end !== undefined) out.push("new start and end"); else if (c.start !== undefined) out.push("new start"); else if (c.end !== undefined) out.push("new end");
  if (c.title) out.push(`title “${c.title}”`);
  if (c.hook) out.push(`opening line “${c.hook}”`);
  for (const [a, b] of Object.entries(c.words || {})) out.push(`caption “${a}” to “${b}”`);
  if (c.crop_side) out.push(`show the ${c.crop_side} side`);
  const t = c.tweaks || {};
  if (t.caption_shift_ms) out.push(`captions ${sec(t.caption_shift_ms)} ${t.caption_shift_ms > 0 ? "later" : "earlier"}`);
  if (t.caption_bed) out.push("darker behind the captions");
  if (t.caption_y) out.push("captions moved");
  if (t.calm) out.push("fewer words at a time");
  if (t.loose) out.push("a wider picture");
  if (t.quality) out.push("a finer picture");
  if (t.keep?.length) out.push("words kept that were cut");
  if (!out.length && c.seed !== undefined) out.push("another version of the same look");
  return out;
}

const KIND = { "job.failed": "Something failed", "job.died": "Work was cut short", "worker.started": "The factory was switched on", "worker.stopped": "The factory was switched off", "worker.swept": "Cleaned up after a crash",
  "worker.waiting": "Waited because the machine was busy", "alarm.idle_blocked": "Nothing could go on" };
export const happened = (kind) => KIND[kind] || cap(kind.replaceAll(/[._]/g, " "));

/** The health check speaks to a terminal. These are the lines that need other words, or a page instead of a command, here. */
const HEALTH = { backup: "Copies of the records", ffmpeg: "Video tools", "video encoder": "Making videos", gpu: "Graphics card", "speech recognition": "Listening", "model files": "Model files", rules: "Permission rules", disk: "Disk", database: "Database",
  provenance: "Where each clip came from", worker: "Switched on", approval: "Who can approve", permissions: "Permissions to read", "permission checks": "Permissions to read again", "language models": "Writing help", publishing: "Posting" };
const SAY = { ffmpeg: "They are installed.", "video encoder": "A test picture was made.", "speech recognition": "It can hear what is said and write captions.", "model files": "Everything it needs to listen and look is here.", rules: "They can be read.",
  database: "Nothing is damaged.", provenance: "Every clip can be traced back to its video.", worker: "The factory is switched on.", approval: "Only you can say yes to a clip.", permissions: "You have read every permission.",
  "permission checks": "None is too old.", publishing: "Nothing is posted by itself. You post by hand." };
const NOTE = { worker: "The factory is switched off, so nothing moves.", "model files": "Some files for listening, looking or speaking are missing.", "language models": "None is set up. The built-in rules choose the moments, and the post texts are plain.",
  approval: "A program on this machine could write your yes by itself, because it uses the same account as the factory. That is fine as long as you trust what runs here.", permissions: "Some permissions on file were never read by a person. They count for nothing until then.", backup: "There is no fresh copy of the records yet. The factory makes one a day while it is on." };
export function healthLine(c) {
  const ids = (c.why.split(": ")[1] || "").split(", ").filter(Boolean).length, good = c.status === "good";
  const out = { title: HEALTH[c.what] || cap(c.what), why: (good ? SAY : NOTE)[c.what] || c.why, fix: good ? "" : c.fix || "" };
  if (!good && (c.what === "approval" && !/this account can replace/.test(c.why) || c.what === "language models" && !/^no /.test(c.why))) out.why = c.why;
  if (good && c.what === "language models") out.why = "It is set up. The table further down says for what.";
  const line = !good && /clipfactory [^.]+/.exec(c.fix || "")?.[0];
  if (line) Object.assign(out, { fix: c.what === "worker" ? "Start it in a terminal on its machine." : "In a terminal on its machine:", act: { do: "command", line } });
  if (!good && c.what === "worker") out.title = "Switched off";
  if (!good && c.what === "backup") Object.assign(out, { fix: "", act: null });
  if (!good && c.what === "approval" && !line) out.fix = "The way to separate them is in docs/OPERATIONS.md, under “Who can approve”.";
  if (good && c.what === "gpu") out.why = /nvenc/i.test(c.why) ? "It helps to make the videos." : "Videos are made without one, which is slower.";
  if (good && c.what === "publishing" && / on /.test(c.why)) out.why = "Posting is switched on. It still needs your yes for each clip.";
  if (c.what === "permissions" && !good) return { ...out, fix: "", act: null, go: ["#/sources/permissions", "Read them"] };
  if (c.what === "permission checks" && !good) return { ...out, why: `${cap(many(ids, "permission"))} ${ids === 1 ? "was" : "were"} last read too long ago. Clips can be made; posting waits.`, fix: "", act: null, go: ["#/sources/permissions", "Read again"] };
  return out;
}
