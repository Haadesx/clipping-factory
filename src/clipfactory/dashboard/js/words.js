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
  ingest: "Copying the file in", prepare: "Preparing", transcribe: "Listening", analyse: "Watching", select: "Choosing moments",
  plan: "Planning the edit", render: "Making the video", qa: "Checking it", package: "Writing the post text",
};

export const JOB = { ingest: "Bringing a file in", source: "Finding clips", clip: "Making a clip", package: "Writing the post text" };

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
  audio: "The sound is bad", rights: "We may not use this", taste: "Just not good",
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
/** Details are written by the checker; the name of its speech engine helps nobody who watches. */
export const plain = (detail) => (detail || "").replace(/\S+:\S+ hears/g, "the checker hears");
export const check = (name) => CHECK[name] || cap(name.split(".").pop().replaceAll("_", " "));

export const PLATFORM = { youtube: "YouTube", tiktok: "TikTok", instagram: "Instagram", facebook: "Facebook", x: "X", snapchat: "Snapchat" };
export const platform = (p) => PLATFORM[p] || cap(p || "");
export const style = (id) => ({ podcast_clean: "Clean podcast", classroom_cards: "Classroom cards", gaming_stack: "Gaming stack", kinetic_bold: "Kinetic bold", documentary_subtle: "Documentary subtle", auto: "Chosen by the factory" })[id] || cap((id || "").replaceAll("_", " "));

const KIND = { "job.failed": "A job failed", "job.died": "A job was cut short", "worker.started": "The worker started", "worker.stopped": "The worker stopped", "worker.swept": "Cleaned up after a crash",
  "worker.waiting": "Waited for the machine", "alarm.idle_blocked": "Nothing could go on" };
export const happened = (kind) => KIND[kind] || cap(kind.replaceAll(/[._]/g, " "));

/** The health check speaks to a terminal. These are the lines that need other words, or a page instead of a command, here. */
const HEALTH = { ffmpeg: "Video tools", "video encoder": "Making videos", gpu: "Graphics card", "speech recognition": "Listening", "model files": "Model files", rules: "Permission rules", disk: "Disk", database: "Database",
  provenance: "Where each clip came from", worker: "Worker", approval: "Who can approve", permissions: "Permissions to read", "permission checks": "Permissions to read again", "language models": "Language models", publishing: "Posting" };
const SAY = { ffmpeg: "The video tools are installed.", "video encoder": "A test picture was made.", gpu: "Videos are made on the processor." };
export function healthLine(c) {
  const ids = (c.why.split(": ")[1] || "").split(", ").filter(Boolean).length;
  const out = { title: HEALTH[c.what] || cap(c.what), why: c.why, fix: c.fix || "" };
  if (c.status === "good" && SAY[c.what] && !/nvenc/.test(c.why)) out.why = SAY[c.what];
  if (c.what === "permissions" && c.status !== "good") return { ...out, why: "Some permissions on file were never read by a person. They count for nothing until then.", fix: "", go: ["#/sources/permissions", "Read them"] };
  if (c.what === "permission checks" && c.status !== "good") return { ...out, why: `${cap(many(ids, "permission"))} ${ids === 1 ? "was" : "were"} last read too long ago. Clips can be made; posting waits.`, fix: "", go: ["#/sources/permissions", "Read again"] };
  return out;
}
