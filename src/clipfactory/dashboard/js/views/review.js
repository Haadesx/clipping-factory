// Watch a clip and answer. Thumb on a phone, keys on a laptop. The answer is about the exact file that is on the screen.
import { h } from "../dom.js";
import { change } from "../api.js";
import { act, about, circled, empty, field, mark, problem, sheet, sorry, struck, thumb, toast } from "../parts.js";
import { REASON, VERDICT, ago, cap, check, clock, dot, many, plain, platform, style, wrong } from "../words.js";

const view = { id: null, sha: null, since: 0, watched: 0, answer: null, compare: null, side: "now", words: false, auto: false, lines: [], linesFor: null, trim: null };
let list = null;                                         // the review list as it was last read
let redraw = () => {};

const player = () => document.querySelector("#stage video.on");
const seen = () => (view.watched += view.since ? (Date.now() - view.since) / 1000 : 0, (view.since = document.hidden ? 0 : Date.now()), Math.round(view.watched));
document.addEventListener("visibilitychange", () => { if (view.id) seen(); });

function begin(clip) {
  if (view.sha === clip.render_sha256 && view.id === clip.clip_id) return;
  Object.assign(view, { id: clip.clip_id, sha: clip.render_sha256, since: Date.now(), watched: 0, answer: null, compare: null, side: "now", trim: null, lines: [], linesFor: null });
}

// ---------------------------------------------------------------- the captions as text
async function lines(clip) {
  if (!clip.captions || view.linesFor === clip.captions) return;
  view.linesFor = clip.captions;
  try {
    const text = await (await fetch(`${clip.captions}/captions.vtt`, { credentials: "same-origin" })).text();
    const t = (x) => x.split(":").reduce((a, b) => a * 60 + Number(b), 0);
    if (view.linesFor !== clip.captions) return;       // he has gone on to another clip
    view.lines = [...text.matchAll(/([\d:.]+) --> ([\d:.]+)[^\n]*\n([\s\S]*?)(?:\n\n|$)/g)].map((m) => ({ from: t(m[1]), to: t(m[2]), text: m[3].replaceAll("\n", " ").trim() }));
    redraw();
  } catch { /* the words are a help, not a need */ }
}

// ---------------------------------------------------------------- playing
function tick() {
  const v = player();
  if (!v) return;
  const bar = document.getElementById("scrub"), at = document.getElementById("at"), button = document.getElementById("play");
  if (bar && !bar.matches(":active")) bar.value = v.currentTime;
  if (bar) bar.setAttribute("aria-valuetext", `${clock(v.currentTime)} of ${clock(v.duration || 0)}`);
  if (at) at.textContent = clock(v.currentTime);
  if (button) button.dataset.on = v.paused ? "" : "yes";
  document.getElementById("stage")?.classList.toggle("playing", !v.paused);
  const sound = document.getElementById("sound");
  if (sound) sound.dataset.on = v.muted ? "yes" : "";
  if (button) button.setAttribute("aria-label", v.paused ? "Play" : "Pause");
  if (view.trim && !v.paused && v.currentTime >= v.duration - view.trim.tail) v.pause();
  const other = document.querySelector("#stage video.before");
  if (other) other.muted = true;                         // the attribute alone does not silence a video that a script made
  if (other && Math.abs(other.currentTime - v.currentTime) > 0.15) other.currentTime = v.currentTime;
  if (other && other.paused !== v.paused) v.paused ? other.pause() : other.play().catch(() => {});
  for (const li of document.querySelectorAll("#words li")) li.classList.toggle("now", v.currentTime >= Number(li.dataset.from) && v.currentTime < Number(li.dataset.to));
}
const toggle = () => { const v = player(); if (v) v.paused ? v.play().catch(() => {}) : v.pause(); };
const hush = () => { const v = player(); if (v) { v.muted = !v.muted; tick(); } };
const seek = (t) => { const v = player(); if (v) { v.currentTime = Math.max(0, Math.min(t, (v.duration || t) - 0.05)); tick(); } };
const step = (d) => { const v = player(); if (v) seek(v.currentTime + d); };

function video(c, on) {
  return h("video", { key: `v-${c.render_sha256}`, class: on ? "on" : "next", src: c.watch, poster: c.thumbnail, preload: on ? "auto" : "metadata", playsinline: true, tabindex: "-1", "aria-hidden": on ? null : "true", "aria-label": on ? c.title || "Clip" : null,
    onclick: on ? toggle : null, ontimeupdate: on ? tick : null, onplay: on ? tick : null, onpause: on ? tick : null, onseeked: on ? tick : null,
    oncanplaythrough: on ? () => { const n = document.querySelector("#stage video.next"); if (n) n.preload = "auto"; } : null,       // the next clip loads once this one can play
    onerror: on ? () => { view.broken = c.render_sha256; redraw(); } : null },
    on && c.captions ? h("track", { kind: "captions", srclang: "en", label: "Captions as text", src: `${c.captions}/captions.vtt` }) : null);
}

// ---------------------------------------------------------------- answering
function onward(clip) {
  const rest = (list?.ready || []).filter((c) => c.clip_id !== clip.clip_id);
  const at = (list?.ready || []).findIndex((c) => c.clip_id === clip.clip_id);
  return rest.length ? rest[Math.min(Math.max(at, 0), rest.length - 1)] : null;
}

async function answer(clip, outcome, extra = {}) {
  if (view.answer) return;
  const next = onward(clip), quiet = matchMedia("(prefers-reduced-motion: reduce)").matches;
  try {
    const seconds = seen();
    await change(`/api/clips/${clip.clip_id}/decide`, { outcome, render_sha256: clip.render_sha256, seconds, ...extra });
  } catch (e) {
    sorry(e);
    dispatchEvent(new Event("refresh"));
    throw e;
  }
  player()?.pause();
  view.answer = outcome;
  redraw();
  if (outcome === "approve") toast(`Approved “${clip.title || clip.clip_id}”.`, { undo: () => act(`/api/clips/${clip.clip_id}/decide`, { outcome: "revoke", render_sha256: clip.render_sha256 }, "The approval is taken back. The clip waits again.") });
  else toast(`Rejected “${clip.title || clip.clip_id}”.`);
  setTimeout(() => {
    view.auto = true;                                  // he pressed a button, so the next clip may start by itself
    location.hash = next ? `#/review/${next.clip_id}` : "#/review";
    dispatchEvent(new Event("refresh"));
  }, quiet ? 250 : 750);
}

const approve = (clip) => answer(clip, "approve").catch(() => {});

const reject = (clip) => sheet("Why not?", [
  h("fieldset", { class: "choice many" }, h("legend", { class: "hidden" }, "Reasons"), Object.entries(REASON).map(([id, text], i) => h("label", null, h("input", { type: "checkbox", name: "reason", value: id, autofocus: i === 0 }), text))),
  field("Anything else?", h("input", { name: "note", autocomplete: "off", maxlength: 500 })),
], { ok: "Reject", danger: true, onok: async (d) => {
  const reasons = d.getAll("reason");
  if (!reasons.length) throw new Error("Choose at least one reason. The factory learns from them");
  await answer(clip, "reject", { reasons, note: d.get("note") || null });
  return true;
} });

/** Take seconds off either end, choose another look, correct a caption word. Makes a new video, which needs a new answer. */
function revise(clip) {
  view.trim = { head: 0, tail: 0 };
  player()?.pause();
  const put = (side, by, out) => {
    view.trim[side] = Math.max(0, Math.round((view.trim[side] + by) * 10) / 10);
    out.closest(".stepper").querySelector("output").textContent = `${view.trim[side].toFixed(1)} s`;
    if (side === "head") seek(view.trim.head);
    else { const v = player(); if (v) seek((v.duration || clip.seconds) - view.trim.tail - 0.1); }
    redraw();
  };
  const stepper = (side, label) => h("div", { class: "stepper" }, h("span", null, label), h("button", { type: "button", class: "plain", "aria-label": `${label}: half a second less`, onclick: (e) => put(side, -0.5, e.currentTarget) }, "−"), h("output", null, "0.0 s"),
    h("button", { type: "button", class: "plain", "aria-label": `${label}: half a second more`, onclick: (e) => put(side, 0.5, e.currentTarget) }, "+"));
  sheet("Change this clip", [
    h("p", { class: "soft" }, "The factory makes the video again from the same moment. The new one waits for your answer; this one is no longer up for approval."),
    stepper("head", "Take off the start"), stepper("tail", "Take off the end"),
    field("Look", h("select", { name: "style" }, h("option", { value: "" }, `Keep “${style(clip.style)}”`), (list?.styles || []).filter((x) => x.id !== clip.style).map((x) => h("option", { value: x.id }, x.name)))),
    h("div", { class: "pair" }, field("Caption word that is wrong", h("input", { name: "heard", autocomplete: "off", autocapitalize: "off" })), field("What it should say", h("input", { name: "right", autocomplete: "off", autocapitalize: "off" }))),
  ], { aside: true, ok: "Make it again", onok: async (d) => {
    const body = {};
    if (view.trim.head || view.trim.tail) body.trim = { head_s: view.trim.head, tail_s: view.trim.tail };
    if (d.get("style")) body.style = d.get("style");
    if (d.get("heard") && d.get("right")) body.words = { [d.get("heard").trim()]: d.get("right").trim() };
    if (!Object.keys(body).length) throw new Error("Nothing is changed yet");
    const next = onward(clip);
    await change(`/api/clips/${clip.clip_id}/revise`, body);
    toast("It is being made again. It comes back here when it is ready.");
    location.hash = next ? `#/review/${next.clip_id}` : "#/review";
    dispatchEvent(new Event("refresh"));
    return true;
  } }).then(() => { view.trim = null; redraw(); });
}

const retry = (clip) => act("/api/retry", { id: clip.clip_id }, "Back in the queue.");

// ---------------------------------------------------------------- drawing
function stage(clip, next) {
  const versions = (clip.versions || []).filter((v) => !v.current && v.watch), before = view.compare && versions.find((v) => v.render_sha256 === view.compare);
  const found = clip.checks.filter((c) => ["fail", "warn"].includes(c.status) && c.at !== null), end = clip.seconds || 1;
  return h("div", { class: before ? "watch both" : "watch", key: "watch" },
    h("div", { id: "stage", class: `${before ? "pair" : ""} show-${view.side}`, key: "stage" },
      clip.watch && view.broken !== clip.render_sha256 ? video(clip, true) : h("div", { class: "blank", key: "blank" }, clip.watch ? "The video cannot be played. Its file may be damaged: make it again." : "There is no video yet."),
      before && h("video", { key: `b-${before.render_sha256}`, class: "before", src: before.watch, muted: true, playsinline: true, preload: "auto", "aria-label": "Earlier version" }),
      next?.watch && video(next, false),
      h("button", { key: "big", class: "big", tabindex: "-1", "aria-hidden": "true", onclick: toggle }, mark("play")),
      view.answer === "approve" && circled(), view.answer === "reject" && struck()),
    h("div", { class: "deck", key: "deck" },
      h("button", { id: "play", class: "quiet", onclick: toggle, "aria-label": "Play" }, mark("play", { class: "p" }), mark("pause", { class: "q" })),
      h("span", { class: "time" }, h("span", { id: "at", "data-own": true }, "0:00"), h("span", { class: "of" }, clock(end))),
      h("div", { class: "track" }, view.trim && [h("i", { class: "cut", style: { left: "0", width: `${(100 * view.trim.head) / end}%` } }), h("i", { class: "cut", style: { right: "0", width: `${(100 * view.trim.tail) / end}%` } })],
        found.map((c) => h("i", { class: "spot", style: { left: `${(100 * c.at) / end}%` } })), h("input", { id: "scrub", type: "range", min: 0, max: end, step: 0.05, value: 0, "aria-label": "Place in the clip", oninput: (e) => seek(Number(e.target.value)) })),
      h("button", { id: "sound", class: "quiet", "aria-label": "Sound on or off", onclick: hush }, mark("sound", { class: "p" }), mark("mute", { class: "q" }))),
    versions.length > 0 && h("div", { class: "versions", key: "versions" },
      h("button", { class: "plain small", "aria-pressed": String(Boolean(before)), onclick: () => { view.compare = before ? null : versions.at(-1).render_sha256; view.side = "now"; redraw(); } }, before ? "Stop comparing" : "Compare with the version before"),
      before && h("span", null, `Left: now, ${style(clip.style)}. Right: before, ${style(before.style)}.`),
      before && h("button", { class: "plain small flip", onclick: () => { view.side = view.side === "now" ? "before" : "now"; redraw(); } }, view.side === "now" ? "Show the one before" : "Show the one now")));
}

function report(clip) {
  const bad = clip.checks.filter((c) => c.status === "fail"), warn = clip.checks.filter((c) => c.status === "warn"), open = clip.checks.filter((c) => c.status === "skip"), good = clip.checks.filter((c) => c.status === "pass");
  const row = (c) => h("li", { key: c.name, class: c.status }, mark(c.status === "pass" ? "tick" : c.status === "fail" ? "cross" : c.status === "warn" ? "stop" : "wait"), h("div", null, h("strong", null, c.status === "pass" ? check(c.name) : c.status === "skip" ? `Could not check: ${check(c.name)}` : wrong(c.name)),
    c.detail && h("p", null, dot(plain(c.detail))), c.status !== "pass" && c.fix && h("p", { class: "fix" }, dot(c.fix)), c.at !== null && c.status !== "pass" && h("button", { class: "link", onclick: () => { seek(c.at); player()?.play().catch(() => {}); } }, `See it at ${clock(c.at)}`)));
  if (!clip.checks.length) return h("section", { class: "report" }, h("h2", null, "Not checked yet"), h("p", { class: "soft" }, "This version has no quality report."));
  return h("section", { class: "report", key: "report" }, h("h2", null, VERDICT[clip.verdict] || "Checked"),
    bad.length + warn.length + open.length ? h("ul", { class: "checks" }, [...bad, ...warn, ...open].map(row)) : h("p", null, `All ${clip.checks.length} checks are fine. They cannot judge whether it is worth watching. You can.`),
    good.length > 0 && bad.length + warn.length + open.length > 0 && h("p", { class: "soft" }, `The other ${good.length} checks are fine.`),
    h("details", { key: "checked" }, h("summary", null, "Everything that was checked"), h("ul", { class: "checks small" }, good.map(row)), h("p", { class: "soft" }, `Checked by ${clip.scorer}, ${Math.round(clip.score)} of 100. The number ranks clips. It does not predict views.`)));
}

function facts(clip) {
  const p = clip.packages[0];
  return h("section", { class: "facts", key: "facts" },
    view.lines.length > 0 && h("details", { open: true, key: "said" }, h("summary", null, "What is said"), h("ol", { id: "words" }, view.lines.map((l) => h("li", { "data-from": l.from, "data-to": l.to }, h("button", { class: "link", onclick: () => seek(l.from + 0.01) }, l.text))))),
    clip.sheet && h("details", { key: "glance" }, h("summary", null, "The whole clip at a glance"), h("img", { src: clip.sheet, class: "sheet-of-frames", loading: "lazy", alt: "Twelve frames of the clip in order, with the area that apps leave free" })),
    p && h("details", { key: "post" }, h("summary", null, `Post text for ${clip.packages.map((x) => platform(x.platform)).join(", ")}`), clip.packages.map((x) => h("div", { class: "post" }, h("h3", null, x.title), h("p", null, x.description), x.hashtags?.length > 0 && h("p", null, x.hashtags.map((t) => `#${t.replace(/^#/, "")}`).join(" ")), x.disclosure && h("p", null, `Ad label: ${x.disclosure}`)))),
    h("details", { key: "why" }, h("summary", null, "Why this moment"), h("p", null, clip.from ? `From ${clock(clip.from[0])} to ${clock(clip.from[1])} of “${clip.source}”.` : ""), clip.why_this_moment?.filter((w) => w.reason).map((w) => h("p", null, dot(cap(w.reason)))), clip.risks.length > 0 && h("p", null, `Marked as risky: ${clip.risks.join(", ")}.`)),
    clip.versions.length > 1 && h("details", { key: "versions" }, h("summary", null, `${clip.versions.length} versions`), h("ul", null, clip.versions.map((v) => h("li", null, `${style(v.style)}, ${ago(v.at)}${v.current ? ", this one" : v.watch ? "" : ", file cleaned up"}`)))));
}

function buttons(clip) {
  const can = clip.state === "awaiting_approval", held = clip.state === "qa_failed";
  if (clip.jobs.length) return h("div", { class: "answers", key: "answers" }, h("p", null, mark("wait"), " This clip is being made again. The new version comes here when it is ready."));
  if (!can && !held) return h("div", { class: "answers", key: "answers" }, h("p", null, clip.decision?.for_this_render ? `${cap(clip.decision.outcome)} by ${clip.decision.by}.` : `This clip is ${clip.state.replaceAll("_", " ")}.`),
    clip.state === "approved" && h("button", { class: "plain", onclick: () => act(`/api/clips/${clip.clip_id}/decide`, { outcome: "revoke", render_sha256: clip.render_sha256 }, "The approval is taken back.") }, "Take the approval back"),
    ["planned", "rendered"].includes(clip.state) && h("button", { class: "plain", onclick: () => retry(clip) }, "Try again"));
  return h("div", { class: "answers", key: "answers" },
    h("button", { class: "no", onclick: () => reject(clip), disabled: Boolean(view.answer) }, mark("cross"), "Reject", h("kbd", null, "R")),
    h("button", { class: "plain", onclick: () => revise(clip), disabled: Boolean(view.answer) }, "Change", h("kbd", null, "C")),
    can && h("button", { class: "yes", onclick: () => approve(clip), disabled: Boolean(view.answer) }, mark("tick"), "Approve", h("kbd", null, "A")));
}

const others = (items, clip, base) => items.length > 1 && h("nav", { class: "others", key: "others", "aria-label": "Other clips" }, items.map((c) => h("a", { href: `#/review/${base}${c.clip_id}`, "aria-current": c.clip_id === clip.clip_id ? "true" : null, "aria-label": c.title || "Untitled", key: c.clip_id }, thumb(c, { width: 54, height: 96 }))));

const help = () => sheet("Keys", h("dl", { class: "keys" }, [["Space", "Play or stop"], ["A", "Approve"], ["R", "Reject"], ["C", "Change"], ["← →", "One second back or on"], ["↑ ↓", "Clip before or after"], ["M", "Sound on or off"]].map(([k, t]) => [h("dt", null, h("kbd", null, k)), h("dd", null, t)])), { ok: "Close" });

export const review = {
  async load(look, rest) {
    list = await look("/api/view/review");
    dispatchEvent(new CustomEvent("ready", { detail: list.ready.length }));
    const heldPage = rest[0] === "held", items = heldPage ? list.held : list.ready;
    const id = (heldPage ? rest[1] : rest[0]) || items[0]?.clip_id;
    if (!id) return { clip: null, heldPage };
    const clip = await look(`/api/view/clip/${encodeURIComponent(id)}`);
    return { clip, heldPage: heldPage || clip.state === "qa_failed" };
  },
  draw(d, { redraw: again }) {
    redraw = again;
    if (!d.clip) return d.heldPage ? empty("The check held nothing back", "Clips that fail a check wait here with the reason.", h("a", { class: "button plain", href: "#/review" }, "Clips to watch"))
      : empty("You have seen them all", list.held.length ? `The check held back ${many(list.held.length, "clip")}. You can look at why.` : "New clips come here by themselves when they are ready.", list.held.length ? h("a", { class: "button plain", href: "#/review/held" }, "See what was held back") : h("a", { class: "button plain", href: "#/queue" }, "See what is being made"));
    const clip = d.clip, items = d.heldPage ? list.held : list.ready;
    begin(clip);
    lines(clip);
    const next = items[(items.findIndex((c) => c.clip_id === clip.clip_id) + 1) % items.length];
    return h("article", { class: "review", key: "review" }, stage(clip, next && next.clip_id !== clip.clip_id ? next : null),
      h("div", { class: "side", key: "side" }, h("header", { key: "head" }, h("h1", null, clip.title || "Untitled"), h("p", { class: "soft" }, `${dot(cap(about(clip)))} ${style(clip.style)}.`)),
        buttons(clip), clip.blocked.length > 0 && h("ul", { class: "problems", key: "blocked" }, clip.blocked.map(problem)), report(clip), facts(clip), others(items, clip, d.heldPage ? "held/" : ""),
        h("p", { class: "soft hint", key: "hint" }, h("button", { class: "link", onclick: help }, "Keys for this page"))));
  },
  drawn() {
    tick();                                            // drawing starts from a still picture; put the playing state back before anyone sees it
    if (!view.auto) return;
    const v = player();
    if (v) { view.auto = false; v.play().catch(() => {}); }
  },
  key(e, d) {
    const clip = d?.clip;
    if (!clip) return;
    const items = d.heldPage ? list.held : list.ready, at = items.findIndex((c) => c.clip_id === clip.clip_id);
    const go = (n) => { const c = items[at + n]; if (c) location.hash = `#/review/${d.heldPage ? "held/" : ""}${c.clip_id}`; };
    const can = clip.state === "awaiting_approval" && !clip.jobs.length, may = can || (clip.state === "qa_failed" && !clip.jobs.length);
    const does = { " ": toggle, a: can && (() => approve(clip)), r: may && (() => reject(clip)), c: may && (() => revise(clip)), arrowleft: () => step(-1), arrowright: () => step(1), arrowup: () => go(-1), arrowdown: () => go(1), m: hush, "?": help }[e.key.toLowerCase()];
    if (!does || (e.key === " " && e.target.tagName === "BUTTON") || e.repeat && !e.key.startsWith("Arrow")) return;
    e.preventDefault();
    does();
  },
  leave() { player()?.pause(); view.id = null; },
};
