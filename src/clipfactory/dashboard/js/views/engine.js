// The machine room: is it healthy, how fast is it, what went wrong, how is it set up.
import { h } from "../dom.js";
import { act, mark, problem } from "../parts.js";
import { STAGE, VERDICT, ago, cap, check, dot, happened, length, many, money, platform, size, healthLine } from "../words.js";

let health = null;
const KINDS = [["ingest", "Bringing files in", "ingest"], ["sources", "Finding clips", "source"], ["clips", "Making clips", "clip"], ["packages", "Writing post texts", "package"]];

function meter(name, used, total, text, tight) {
  const p = Math.min(100, Math.max(0, (100 * used) / total));
  return h("div", { class: "meter" }, h("span", null, name), h("div", { class: `gauge ${tight ? "tight" : ""}`, role: "meter", "aria-label": name, "aria-valuenow": Math.round(p), "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuetext": text }, h("span", { style: { width: `${p}%` } })), h("span", { class: "soft" }, text));
}

function speed(d) {
  const stages = d.speed.stages, most = Math.max(...stages.map((x) => x.median_s), 1);
  if (!stages.length) return h("p", { class: "soft" }, "Nothing has been timed yet. The first finished job fills this in.");
  return h("table", { class: "bars" }, h("caption", { class: "hidden" }, "Usual time for each stage"), h("thead", null, h("tr", null, h("th", { scope: "col" }, "Stage"), h("th", { scope: "col" }, "Usual time"), h("th", { scope: "col", class: "wide-only" }, "Longest"), h("th", { scope: "col", class: "wide-only" }, "Times"))),
    h("tbody", null, stages.map((x) => h("tr", { title: `${STAGE[x.stage] || x.stage}: usually ${length(x.median_s)}, longest ${length(x.longest_s)}, ${many(x.times, "time")}` }, h("th", { scope: "row" }, STAGE[x.stage] || cap(x.stage)), h("td", null, h("span", { class: "barline" }, h("span", { class: "barfill", style: { width: `${Math.max(0.5, (78 * x.median_s) / most)}%` } }), h("span", { class: "value" }, x.median_s < 1 ? "under 1 s" : length(x.median_s)))), h("td", { class: "amount wide-only" }, x.longest_s < 1 ? "under 1 s" : length(x.longest_s)), h("td", { class: "amount wide-only" }, x.times)))));
}

const setting = (name, value, text) => h("tr", null, h("th", { scope: "row" }, name), h("td", null, value), h("td", { class: "soft" }, text));

export const engine = {
  async load(look) {
    const d = await look("/api/view/engine");
    look("/api/view/health").then((x) => { health = x; dispatchEvent(new Event("drawn-late")); }).catch(() => {});
    return d;
  },
  draw(d, { redraw }) {
    addEventListener("drawn-late", redraw, { once: true });
    const m = d.machine, q = d.quality, s = d.settings, bad = health?.checks.filter((c) => c.status === "bad") || [], notes = health?.checks.filter((c) => c.status === "note") || [], good = health?.checks.filter((c) => c.status === "good") || [];
    const line = !health ? "Looking at the machine…" : bad.length ? `${cap(many(bad.length, "thing"))} ${bad.length === 1 ? "is" : "are"} broken.` : notes.length ? `It can work. ${cap(many(notes.length, "note"))} for you.` : "Everything is as it should be.";
    const paused = (kind) => d.paused.includes("all") || d.paused.includes(kind);
    const measured = d.models.some((x) => Object.keys(x.measured).length);
    return [
      h("section", { class: "lead", key: "lead" }, h("h1", null, "Engine"), h("p", { class: "state" }, line)),
      h("div", { class: "two", key: "one" }, h("section", null, h("h2", null, "Health"), bad.length + notes.length > 0 && h("ul", { class: "problems" }, bad.map((c) => problem(healthLine(c))), notes.map((c) => h("li", { class: "problem note", key: c.what }, mark("wait"), ((x) => h("div", null, h("h3", null, x.title), h("p", null, dot(cap(x.why))), x.fix && h("p", { class: "fix" }, dot(x.fix)), x.go && h("p", null, h("a", { href: x.go[0] }, x.go[1]))))(healthLine(c))))),
        good.length > 0 && h("details", null, h("summary", null, `${many(good.length, "thing")} in order`), h("ul", { class: "checks small" }, good.map((c) => h("li", { class: "pass" }, mark("tick"), h("div", null, h("strong", null, healthLine(c).title), h("p", null, dot(cap(healthLine(c).why))))))))),
      h("section", null, h("h2", null, "Machine"), meter("Processor", m.cpu_percent ?? 0, 100, m.cpu_percent === null ? "Not known" : `${m.cpu_percent}% busy, ${m.cores} cores`),
        m.gpus.length ? m.gpus.map((g) => meter(g.name, g.busy_percent ?? 0, 100, `${g.busy_percent ?? "?"}% busy, ${size(g.free_mb * 1e6)} free`)) : h("div", { class: "meter" }, h("span", null, "Graphics card"), h("span", { class: "soft wide" }, "None was found. Videos are made on the processor.")),
        meter("Disk", m.disk_total_bytes - m.disk_free_bytes, m.disk_total_bytes, `${size(m.disk_free_bytes)} free, ${size(m.kept_free_bytes)} always kept free`, m.disk_free_bytes < m.kept_free_bytes * 1.2), meter("Our files", m.ours_bytes, m.quota_bytes, `${size(m.ours_bytes)} of ${size(m.quota_bytes)} allowed`, m.ours_bytes > 0.9 * m.quota_bytes),
        h("p", { class: "soft" }, m.ram_free_mb ? `${size(m.ram_free_mb * 1e6)} of memory is free.` : "")) ),
      h("div", { class: "two", key: "two" }, h("section", null, h("h2", null, "How long things take"), speed(d), h("p", { class: "soft" }, `${cap(many(d.speed.renders, "video"))} made, ${d.speed.renders_last_24h} in the last day, from ${length(d.speed.source_hours * 3600)} of footage.`)),
        h("section", null, h("h2", null, "What the check says"), q.clips_checked ? [h("ul", { class: "count" }, Object.entries(q.verdicts).map(([k, n]) => h("li", null, h("b", null, n), ` ${VERDICT[k].toLowerCase()}`))),
          Object.keys(q.failed_checks).length > 0 && [h("h3", null, "What fails most"), h("ul", { class: "count" }, Object.entries(q.failed_checks).map(([k, n]) => h("li", null, `“${check(k)}”, ${many(n, "time")}`)))], Object.keys(q.answers_by_people).length > 0 && [h("h3", null, "What you answered"), h("ul", { class: "count" }, Object.entries(q.answers_by_people).map(([k, n]) => h("li", null, h("b", null, n), ` ${k}`)))], q.degraded_results > 0 && h("p", null, `${cap(many(q.degraded_results, "result"))} ${q.degraded_results === 1 ? "was" : "were"} made with something missing.`)] : h("p", { class: "soft" }, "No clip has been checked yet."))),
      h("section", { key: "models" }, h("h2", null, "Language models"), d.models.length ? [h("table", { class: "book" }, h("thead", null, h("tr", null, ["Model", "Ready", "Used for", "Measured", "Paid by"].map((x) => h("th", { scope: "col" }, x)))), h("tbody", null, d.models.map((x) => h("tr", null, h("td", null, h("strong", null, x.alias), h("br"), h("span", { class: "soft" }, x.model)), h("td", null, x.ready ? "Yes" : dot(`No: ${x.why}`)), h("td", null, x.used_by.map((t) => cap(t.replaceAll("_", " "))).join(", ") || "Nothing"),
        h("td", null, Object.entries(x.measured).map(([t, n]) => `${cap(t.replaceAll("_", " "))} ${n.toFixed(2)}`).join(", ") || "Not measured"), h("td", null, { api: "Call", electricity: "Electricity", subscription: "Subscription" }[x.billing]))))), !measured && h("p", { class: "soft narrow" }, "No model here has a measured score yet. scripts/eval_selection.py measures them against moments that people marked."), h("p", { class: "soft" }, `${money(d.api_spent_today_micros)} of ${`$${s.budget_usd}`} spent on calls today.`)]
        : h("p", { class: "narrow" }, "None is set up. The built-in rules choose the moments and the post text is the plain version. Name a model under llm in the config file to change that.")),
      h("div", { class: "two", key: "three" }, h("section", null, h("h2", null, "What happened"), d.troubles.length ? h("ul", { class: "rows" }, d.troubles.slice(0, 12).map((t, i) => h("li", { key: `t${t.at}-${i}`, class: t.level === "error" ? "bad" : "" }, h("div", null, h("h3", null, `${happened(t.kind)}${t.title ? `: “${t.title}”` : ""}`), h("p", { class: "soft" }, `${dot(cap(t.data.error || t.data.why || (t.kind === "worker.swept" ? `${t.data.jobs} jobs and ${t.data.files} files were left over` : "")))} ${cap(ago(t.at))}.`))))) : h("p", { class: "soft" }, "Nothing has gone wrong.")),
        h("section", null, h("h2", null, "Switches"), h("ul", { class: "switches" }, KINDS.map(([kind, name, id]) => h("li", { key: kind }, h("span", null, name), h("button", { class: "switch", role: "switch", "aria-checked": String(!paused(id)), "aria-label": name, onclick: () => act(paused(id) ? "/api/resume" : "/api/pause", { kind: d.paused.includes("all") ? "all" : kind }, paused(id) ? "Going again." : "Paused. A running job finishes first.") }, paused(id) ? "Paused" : "On")))),
          h("h2", null, "Settings"), h("p", { class: "soft" }, "Changed in the config file, not here."), h("table", { class: "plain-table" }, h("tbody", null,
            setting("Posting", s.publishing ? "On" : "Off", s.publishing ? "Still needs your yes for each clip." : "Nothing can leave this machine by itself."), setting("Work for money", s.money ? "On" : "Off", "Your yes to anything with money attached."), setting("Mode", cap(s.mode), s.mode === "research" ? "Local tries only; nothing gets a post text." : "Clips get a post text and wait for you."),
            setting("Graphics card", { off: "Not used", encode: "For making videos", all: "For everything" }[s.gpu], "Only when others leave room."), setting("Processor", many(s.threads, "thread"), "The most one job may use."), setting("Hours for heavy work", s.windows.join(", ") || "Any time", ""), setting("Platforms", s.platforms.map(platform).join(", ") || "As the format says", ""), setting("Tries", s.tries, "Then a job is set aside for you."), setting("Your sign-in", `${s.session_minutes} min`, "For decisions. Looking lasts longer.")))) ),
    ];
  },
};
