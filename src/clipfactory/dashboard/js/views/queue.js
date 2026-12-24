import { h } from "../dom.js";
import { act, copy, empty, first, problem, sheet, strip } from "../parts.js";
import { JOB, ago, cap, dot, length, many, platform } from "../words.js";

const what = (j) => (j.kind === "source" && j.clips ? `Finding ${many(j.clips, "clip")}` : j.kind === "package" ? `Writing the words for ${platform(j.platform)}` : JOB[j.kind]);
const stop = (j) => h("button", { class: "quiet", onclick: () => sheet("Stop this?", h("p", null, `“${j.title}” is not made for now. What is finished stays, and you can try it again later.`), { ok: "Stop it", danger: true, onok: () => act("/api/cancel", { id: j.job_id }, "Stopped.", { quiet: true, pass: true }) }) }, "Stop");
const ui = { waits: false, ended: false };
const waiting = (j) => h("li", { key: j.job_id }, h("div", null, h("h3", null, j.title), h("p", { class: "soft" }, `${what(j)}. ${j.why}`)), stop(j));
const over = (j) => h("li", { key: j.job_id }, h("div", null, h("h3", null, j.clip_id ? h("a", { href: `#/review/${j.clip_id}` }, j.title) : j.title),
  h("p", { class: j.state === "failed" ? "wrong" : "soft" }, `${what(j)}. ${END[j.state]}${j.state === "done" && j.seconds ? ` in ${length(j.seconds)}` : ""}, ${ago(j.at)}.${j.why ? ` ${dot(cap(j.why))}` : ""}`)), j.state === "failed" && h("button", { class: "plain", onclick: () => act("/api/retry", { id: j.clip_id || j.job_id }, "It is trying again.") }, "Try again"));
const END = { done: "Done", failed: "Failed", cancelled: "Stopped" };

/** One cause, one entry, however many jobs it holds up. */
function causes(blocked) {
  const by = new Map();
  for (const j of blocked) {
    const k = `${j.kind}|${j.step.what}|${j.step.why}`;
    by.set(k, [...(by.get(k) || []), j]);
  }
  return [...by.values()].map((js) => ({ ...js[0].step, title: `${js.length > 1 ? `${js.length} times: ` : ""}${what(js[0])} for ${js.slice(0, 3).map((j) => `“${j.title}”`).join(", ")}${js.length > 3 ? ` and ${js.length - 3} more` : ""}` }));
}

export const queue = {
  load: (look) => look("/api/view/queue"),
  draw(d, { pulse, redraw }) {
    const all = d.paused.includes("all"), live = pulse ?? d.worker;
    const line = all ? "Paused. What is running finishes; nothing new starts." : !live.running ? "The factory is switched off, so nothing moves. Start it in a terminal on its machine:" : live.waiting ? `Work is waiting: ${dot(live.waiting)}` : d.running.length ? `${cap(many(d.running.length, "thing"))} being made, ${d.waiting.length} waiting.` : d.waiting.length ? `${cap(many(d.waiting.length, "thing"))} ${d.waiting.length === 1 ? "waits" : "wait"}.` : "It is ready and has nothing to do.";
    const nothing = !d.running.length && !d.waiting.length && !d.blocked.length && !d.over.length;
    const lately = d.over.filter((j) => j.kind !== "package" || j.state !== "done");   // a post text that worked is not news
    const [waits, moreWaits] = first(d.waiting, 6, ui.waits, waiting, () => { ui.waits = true; redraw(); }), [ended, moreEnded] = first(lately, 6, ui.ended, over, () => { ui.ended = true; redraw(); });
    return [
      h("section", { class: "lead", key: "lead" }, h("h1", null, "At work"), h("p", { class: "state" }, line), h("div", { class: "doing" },
        all ? h("button", { class: "main", onclick: () => act("/api/resume", { kind: "all" }, "Going again.") }, "Go on") : h("button", { class: "plain", onclick: () => act("/api/pause", { kind: "all" }, "Paused. What is running finishes first.") }, "Pause everything"),
        !live.running && h("div", { class: "command" }, h("code", null, "clipfactory worker --background"), h("button", { class: "plain small", onclick: () => copy("clipfactory worker --background") }, "Copy")))),
      nothing && empty("Nothing to do", "Choose a video and ask for clips.", h("a", { class: "button main", href: "#/sources" }, "Go to Videos")),
      d.running.length > 0 && h("section", { key: "run" }, h("h2", null, "Being made"), d.running.map((j) => h("div", { class: "job", key: j.job_id }, h("div", { class: "head" }, h("div", null, h("h3", null, j.title), h("p", { class: "soft" }, `${what(j)}. Running for ${length(pulse?.doing?.find((x) => x.job === j.job_id)?.seconds ?? j.seconds)}.`)), stop(j)), strip(j, pulse)))),
      d.blocked.length > 0 && h("section", { key: "blocked" }, h("h2", null, "Cannot go on"), h("ul", { class: "problems" }, causes(d.blocked).map(problem))),
      d.waiting.length > 0 && h("section", { key: "wait" }, h("h2", null, "Waiting"), h("ul", { class: "rows" }, waits), moreWaits && h("p", { class: "after" }, moreWaits)),
      lately.length > 0 && h("section", { key: "over" }, h("h2", null, "Lately"), h("ul", { class: "rows" }, ended), moreEnded && h("p", { class: "after" }, moreEnded)),
    ];
  },
};
