// The machine: is it healthy, is there room, what kinds of work are on. The rest is one click away.
import { h } from "../dom.js";
import { act, mark, problem, remedy } from "../parts.js";
import { STAGE, VERDICT, ago, cap, dot, happened, length, many, money, platform, size, healthLine, wrong } from "../words.js";

let health = null;
const KINDS = [["ingest", "Copying videos in", "ingest"], ["sources", "Finding clips", "source"], ["clips", "Making clips", "clip"], ["packages", "Writing the words for posts", "package"]];
const TASK = { propose_moments: "Finding moments", select_moments: "Choosing moments", compare_moments: "Comparing moments", judge_moment: "Judging moments", write_hook: "Opening lines", write_copy: "Post texts", categorise: "Sorting", qc_frames: "Looking at pictures" };
const task = (t) => TASK[t] || cap(t.replaceAll("_", " "));

function meter(name, used, total, text, tight) {
  const p = Math.min(100, Math.max(0, (100 * used) / total));
  return h("div", { class: "meter" }, h("span", null, name), h("div", { class: `gauge ${tight ? "tight" : ""}`, role: "meter", "aria-label": name, "aria-valuenow": Math.round(p), "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuetext": text }, h("span", { style: { width: `${p}%` } })), h("span", { class: "soft" }, text));
}

function speed(d) {
  const stages = d.speed.stages, most = Math.max(...stages.map((x) => x.median_s), 1);
  if (!stages.length) return h("p", { class: "soft" }, "Nothing has been timed yet. The first clip fills this in.");
  return [h("table", { class: "bars" }, h("caption", { class: "hidden" }, "Usual time for each step"), h("thead", null, h("tr", null, h("th", { scope: "col" }, "Step"), h("th", { scope: "col" }, "Usual time"), h("th", { scope: "col", class: "wide-only" }, "Longest"), h("th", { scope: "col", class: "wide-only" }, "Times"))),
    h("tbody", null, stages.map((x) => h("tr", { title: `${STAGE[x.stage] || x.stage}: usually ${length(x.median_s)}, longest ${length(x.longest_s)}, ${many(x.times, "time")}` }, h("th", { scope: "row" }, STAGE[x.stage] || cap(x.stage)), h("td", null, h("span", { class: "barline" }, h("span", { class: "barfill", style: { width: `${Math.max(0.5, (78 * x.median_s) / most)}%` } }), h("span", { class: "value" }, x.median_s < 1 ? "under 1 s" : length(x.median_s)))), h("td", { class: "amount wide-only" }, x.longest_s < 1 ? "under 1 s" : length(x.longest_s)), h("td", { class: "amount wide-only" }, x.times))))),
  h("p", { class: "soft" }, `${cap(many(d.speed.renders, "video"))} made, ${d.speed.renders_last_24h} in the last day, from ${length(d.speed.source_hours * 3600)} of footage.`)];
}

function verdicts(q) {
  if (!q.clips_checked) return h("p", { class: "soft" }, "No clip has been checked yet.");
  const fails = Object.entries(q.failed_checks), said = Object.entries(q.answers_by_people);
  return h("div", { class: "two" }, h("div", null, h("ul", { class: "count" }, Object.entries(q.verdicts).map(([k, n]) => h("li", null, h("b", null, n), ` ${VERDICT[k].toLowerCase()}`))), q.degraded_results > 0 && h("p", { class: "soft" }, `${cap(many(q.degraded_results, "time"))} something was missing while it worked.`)),
    h("div", null, fails.length > 0 && [h("h3", null, "What goes wrong most"), h("ul", { class: "count" }, fails.map(([k, n]) => h("li", null, `${wrong(k)}, ${many(n, "time")}`)))], said.length > 0 && [h("h3", null, "What you answered"), h("ul", { class: "count" }, said.map(([k, n]) => h("li", null, h("b", null, n), ` ${k === "revoked" ? "taken back" : k}`)))]));
}

function helpers(d) {
  if (!d.models.length) return h("p", { class: "narrow" }, "Nobody helps with writing. The built-in rules choose the moments, and post texts are plain. To change that, name a model under llm in the settings file.");
  const measured = d.models.some((x) => Object.keys(x.measured).length);
  return [h("table", { class: "book" }, h("thead", null, h("tr", null, ["Name", "Ready", "Helps with", "How good", "Costs"].map((x) => h("th", { scope: "col" }, x)))), h("tbody", null, d.models.map((x) => h("tr", null, h("td", null, h("strong", null, x.alias), h("br"), h("span", { class: "soft" }, x.model)), h("td", null, x.ready ? "Yes" : dot(`No: ${x.why}`)), h("td", null, x.used_by.map(task).join(", ") || "Nothing"),
    h("td", null, Object.entries(x.measured).map(([t, n]) => `${task(t)} ${n.toFixed(2)}`).join(", ") || "Not measured"), h("td", null, { api: "Each use", electricity: "Electricity", subscription: "Subscription" }[x.billing]))))), !measured && h("p", { class: "soft narrow" }, "Nobody has measured yet how good they are at this. scripts/eval_selection.py compares them with moments that people marked."),
  h("p", { class: "soft" }, `${money(d.api_spent_today_micros)} of $${d.settings.budget_usd} spent on them today.`)];
}

const news = (rows) => (rows.length ? h("ul", { class: "rows" }, rows.slice(0, 12).map((t, i) => h("li", { key: `t${t.at}-${i}`, class: t.level === "error" ? "bad" : "" }, h("div", null, h("h3", null, `${happened(t.kind)}${t.title ? `: “${t.title}”` : ""}`), h("p", { class: "soft" }, `${dot(cap(t.data.error || t.data.why || (t.kind === "worker.swept" ? `${many(t.data.jobs, "piece")} of work and ${many(t.data.files, "file")} were left over` : "")))} ${cap(ago(t.at))}.`))))) : h("p", { class: "soft" }, "Nothing has gone wrong."));

function settings(s) {
  const row = (name, value, text) => h("tr", null, h("th", { scope: "row" }, name), h("td", null, value), h("td", { class: "soft" }, text));
  return [h("p", { class: "soft" }, "These are changed in the settings file, not here."), h("table", { class: "plain-table" }, h("tbody", null,
    row("Posting by itself", s.publishing ? "On" : "Off", s.publishing ? "Still needs your yes for each clip." : "Nothing can leave this machine by itself."), row("Work for money", s.money ? "On" : "Off", "Your yes to anything with money attached."), row("Post texts", s.mode === "research" ? "Off" : "On", s.mode === "research" ? "It only tries things out; no clip gets words for a post." : "Clips get their words and then wait for you."),
    row("Graphics card", { off: "Not used", encode: "For making videos", all: "For everything" }[s.gpu], "Only when others leave room."), row("Processor", many(s.threads, "core"), "The most that one piece of work may use."), row("Hours for big work", s.windows.join(", ") || "Any time", ""), row("Apps", s.platforms.map(platform).join(", ") || "As the format says", ""), row("Tries", s.tries, "After that it waits for you."), row("Your sign-in", `${s.session_minutes} min`, "For deciding. Looking lasts longer.")))];
}

const drawer = (key, name, line, body) => h("details", { key, class: "drawer" }, h("summary", null, h("strong", null, name), h("span", { class: "soft" }, line)), h("div", null, body));

export const engine = {
  async load(look) {
    const d = await look("/api/view/engine");
    look("/api/view/health").then((x) => { health = x; dispatchEvent(new Event("drawn-late")); }).catch(() => {});
    return d;
  },
  draw(d, { redraw }) {
    addEventListener("drawn-late", redraw, { once: true });
    const m = d.machine, q = d.quality, s = d.settings, by = (x) => health?.checks.filter((c) => c.status === x) || [], bad = by("bad"), notes = by("note"), good = by("good");
    const line = !health ? "Looking at the machine…" : bad.length ? `${cap(many(bad.length, "thing"))} ${bad.length === 1 ? "is" : "are"} broken.` : notes.length ? `It can work. ${cap(many(notes.length, "note"))} for you.` : "Everything is as it should be.";
    const paused = (kind) => d.paused.includes("all") || d.paused.includes(kind), clip = d.speed.stages.filter((x) => ["plan", "render", "qa"].includes(x.stage)).reduce((a, x) => a + x.median_s, 0), wrongs = d.troubles.filter((t) => ["job.failed", "job.died"].includes(t.kind)).length;
    const note = (c) => { const x = healthLine(c); return h("li", { class: "problem note", key: c.what }, mark("wait"), h("div", null, h("h3", null, x.title), h("p", null, dot(cap(x.why))), x.fix && h("p", { class: "fix" }, dot(x.fix)), x.go && h("p", null, h("a", { href: x.go[0] }, x.go[1])), remedy(x))); };
    return [
      h("section", { class: "lead", key: "lead" }, h("h1", null, "Machine"), h("p", { class: "state" }, line)),
      h("div", { class: "two", key: "one" }, h("section", null, h("h2", null, bad.length ? "Broken" : "For you to know"), bad.length + notes.length > 0 ? h("ul", { class: "problems" }, bad.map((c) => problem(healthLine(c))), notes.map(note)) : h("p", { class: "soft" }, "Nothing."),
        good.length > 0 && h("details", null, h("summary", null, `${many(good.length, "thing")} in order`), h("ul", { class: "checks small" }, good.map((c) => h("li", { class: "pass" }, mark("tick"), h("div", null, h("strong", null, healthLine(c).title), h("p", null, dot(cap(healthLine(c).why))))))))),
      h("section", null, h("h2", null, "Room"), meter("Disk", m.disk_total_bytes - m.disk_free_bytes, m.disk_total_bytes, `${size(m.disk_free_bytes)} free`, m.disk_free_bytes < m.kept_free_bytes * 1.2), meter("Our files", m.ours_bytes, m.quota_bytes, `${size(m.ours_bytes)} of ${size(m.quota_bytes)} they may take`, m.ours_bytes > 0.9 * m.quota_bytes),
        meter("Processor", m.cpu_percent ?? 0, 100, m.cpu_percent === null ? "Not known" : `${m.cpu_percent}% busy`), m.gpus.map((g) => meter("Graphics card", g.busy_percent ?? 0, 100, `${g.busy_percent ?? "?"}% busy, ${size(g.free_mb * 1e6)} free`)),
        h("h2", null, "What it may do"), h("ul", { class: "switches" }, KINDS.map(([kind, name, id]) => h("li", { key: kind }, h("span", null, name), h("button", { class: "switch", role: "switch", "aria-checked": String(!paused(id)), "aria-label": name, onclick: () => act(paused(id) ? "/api/resume" : "/api/pause", { kind: d.paused.includes("all") ? "all" : kind }, paused(id) ? "Going again." : "Paused. What is running finishes first.") }, paused(id) ? "Paused" : "On")))))),
      h("section", { class: "drawers", key: "more" }, h("h2", null, "More about it"),
        drawer("speed", "How long things take", clip ? `One clip takes about ${length(clip)} to make` : "Not known yet", speed(d)), drawer("checks", "What the check says", q.clips_checked ? `${cap(many(q.clips_checked, "clip"))} checked, ${q.verdicts.pass || 0} passed` : "No clip checked yet", verdicts(q)),
        drawer("news", "What happened lately", wrongs ? `${cap(many(wrongs, "thing"))} went wrong` : "Nothing went wrong", news(d.troubles)), drawer("models", "Who helps with writing", d.models.length ? `${d.models.filter((x) => x.ready).length} of ${d.models.length} ready` : "Nobody; the built-in rules do it", helpers(d)), drawer("settings", "Settings", s.publishing || s.money ? "Look at posting and money" : "Nothing is posted by itself, and no work for money", settings(s))),
    ];
  },
};
