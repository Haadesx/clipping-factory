// The five-second page: what waits for his eyes, what is stuck, whether it runs.
import { h } from "../dom.js";
import { act, empty, mark, problem, strip, thumb } from "../parts.js";
import { ago, cap, dot, length, many, STAGE, VERDICT, healthLine } from "../words.js";

let health = null;

function headline(d) {
  const n = d.ready.length;
  if (n) return `${many(n, "clip")} ${n === 1 ? "waits" : "wait"} for your eyes`;
  if (d.stuck.some((x) => x.level === "stop")) return "Something needs you";
  if (d.running.length) return "Nothing needs you";
  return d.sources ? "All quiet" : "Bring in a first video";
}

function sentence(d, live) {
  const w = live ?? d.worker, job = d.running[0], now = live?.doing?.find((x) => x.job === job?.job_id);
  if (d.paused.includes("everything")) return "The factory is paused. What was running finishes; nothing new starts.";
  if (job) {
    const stage = now?.stage ?? job.stage, percent = now?.percent ?? job.percent;
    const more = d.queued ? ` ${cap(many(d.queued, "more job"))} ${d.queued === 1 ? "waits" : "wait"} after it.` : "";
    return `It is working on “${job.title}”${stage ? `: ${STAGE[stage].toLowerCase()}${percent ? `, ${percent}%` : ""}` : ""}.${more}`;
  }
  if (!w.running) return d.queued ? "The worker is not running, so nothing moves." : "The worker is not running. Nothing is waiting for it.";
  if (w.waiting) return `Work is waiting: ${dot(w.waiting)}`;
  return d.last_finished ? `Nothing is running. The last clip was finished ${ago(d.last_finished)}.` : "Nothing is running and nothing is waiting.";
}

const look = (c) => c.verdict === "pass" ? "Passed the check" : c.reasons?.length ? `${VERDICT[c.verdict]}: ${many(c.reasons.length, "thing")} to look at` : VERDICT[c.verdict] || "Not checked";

const hung = (c) => h("li", { key: c.clip_id }, h("a", { href: `#/review/${c.clip_id}`, class: "strip" }, h("span", { class: "film" }, thumb(c, { width: 270, height: 480 }), h("span", { class: "len" }, length(c.seconds))),
  h("span", { class: "tape" }, h("strong", null, c.title || "Untitled"), h("span", { class: c.verdict === "pass" ? "" : "doubt" }, look(c)))));

function checks() {
  if (!health) return h("p", { class: "soft" }, "Looking at the machine…");
  const bad = health.checks.filter((c) => c.status === "bad"), notes = health.checks.filter((c) => c.status === "note");
  return [h("p", null, bad.length ? `${cap(many(bad.length, "thing"))} ${bad.length === 1 ? "is" : "are"} broken.` : "Everything it needs is there."),
    bad.length > 0 && h("ul", { class: "problems" }, bad.map((c) => problem(healthLine(c)))),
    notes.length > 0 && h("p", { class: "soft" }, `${cap(many(notes.length, "note"))} on the `, h("a", { href: "#/engine" }, "Engine page"), ".")];
}

export const now = {
  async load(look) {
    const d = await look("/api/view/now");
    dispatchEvent(new CustomEvent("ready", { detail: d.ready.length }));
    look("/api/view/health").then((x) => { health = x; dispatchEvent(new Event("drawn-late")); }).catch(() => {});
    return d;
  },
  draw(d, { pulse, redraw }) {
    addEventListener("drawn-late", redraw, { once: true });
    const stops = d.stuck.length, nothing = !d.sources && !d.ready.length;
    return [
      h("div", { class: "floor", key: "floor" }, h("section", { class: "lead", key: "lead" }, h("h1", null, headline(d)), h("p", { class: "state" }, sentence(d, pulse)),
        h("div", { class: "doing" }, d.ready.length > 0 && h("a", { class: "button main", href: `#/review/${d.ready[0].clip_id}` }, mark("play"), "Start watching"),
          d.paused.includes("everything") && h("button", { class: "main", onclick: () => act("/api/resume", { kind: "all" }, "Going again.") }, "Go on"),
          d.held > 0 && h("a", { href: "#/review/held" }, `${many(d.held, "clip")} the check held back`), d.ready_to_post > 0 && h("a", { href: "#/library" }, `${many(d.ready_to_post, "clip")} ready to post`)),
        stops > 0 && h("p", { class: "hold" }, h("a", { href: "#/now", onclick: (e) => { e.preventDefault(); document.getElementById("stuck").scrollIntoView(); } }, mark("stop", { class: "alarm" }), `${cap(many(stops, "thing"))} ${stops === 1 ? "is" : "are"} stuck: ${d.stuck[0].title}`))),
      d.ready.length > 0 && h("ul", { class: "bin", key: "bin", "aria-label": "Clips to watch" }, d.ready.map(hung)),
        h("section", { class: "stuck", id: "stuck", key: "stuck" }, h("h2", null, stops ? "Stuck" : "Nothing is stuck"), stops ? h("ul", { class: "problems" }, d.stuck.map(problem)) : h("p", { class: "soft" }, "When something cannot go on by itself, it shows here with the one thing that helps."),
          d.permissions_to_read > 0 && h("p", { class: "soft after" }, `${cap(many(d.permissions_to_read, "permission"))} on file ${d.permissions_to_read === 1 ? "waits" : "wait"} for a person to read the proof. `, h("a", { href: "#/sources/permissions" }, "Read them"), " when you want to use one."))),
      nothing && empty("There is no video here yet", "Tell the factory who allows what, then add a video under that permission. The Sources page shows both steps.", h("a", { class: "button main", href: "#/sources" }, "Go to Sources")),
      h("div", { class: "two", key: "two" },
        h("section", null, h("h2", null, "At work"), d.running.length ? d.running.map((j) => h("div", { class: "job", key: j.job_id }, h("h3", null, j.title), strip(j, pulse))) : h("p", { class: "soft" }, "Nothing is running right now.")),
        h("section", null, h("h2", null, "Health"), checks())),
    ];
  },
};
