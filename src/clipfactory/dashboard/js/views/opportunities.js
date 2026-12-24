import { h } from "../dom.js";
import { empty, problem } from "../parts.js";
import { cap, dot, many, money, platform } from "../words.js";

const STATUS = { ready: "Ready", needs_action: "Needs something first", not_worth_it: "Not worth the work", pay_unknown: "Pay is not known", blocked: "Not possible" };
const ui = { only: null, all: false };
const FIRST = 10;
const chores = (r) => r.next_steps.filter((x) => x.do);

/** The step that nearly every campaign needs is said once, above the list. */
function shared(rows) {
  const n = new Map();
  for (const r of rows) for (const x of chores(r).slice(0, 1)) n.set(x.do, (n.get(x.do) || 0) + 1);
  const [step, times] = [...n].sort((a, b) => b[1] - a[1])[0] || [];
  return rows.length > 3 && times > rows.length * 0.6 ? step : null;
}

function campaign(r, same) {
  const steps = chores(r), first = steps.find((x) => x.do !== same);
  const pay = r.net_expected_micros === null ? "The pay is not known." : `Ten clips might bring ${money(r.net_expected_micros)}. Careful guess ${money(r.net_cautious_micros)}, lucky guess ${money(r.net_hopeful_micros)}.`;
  return h("li", { key: r.id }, h("span", { class: "place", "aria-label": `Place ${r.rank}` }, r.rank), h("div", null, h("h3", null, r.name), h("p", { class: "soft" }, `${r.market}${r.rate_micros ? `, ${money(r.rate_micros)} for 1,000 views` : ""}${r.platforms.length ? `, on ${r.platforms.map(platform).join(", ")}` : ""}.${r.read_on ? ` Read ${r.read_on}.` : ""}`), h("p", null, pay),
    first ? h("p", { class: "fix" }, h("strong", null, first.who === "campaign" ? "Find out: " : "First: "), dot(first.do)) : r.status === "ready" ? h("p", { class: "fix" }, "Nothing stands in the way.") : null,
    h("details", null, h("summary", null, steps.length > 1 ? `Why this place, and all ${steps.length} steps` : "Why this place"), h("ul", null, r.explanation.filter((x) => !x.startsWith("No rule says")).map((x) => h("li", null, x))), steps.length > 1 && [h("h4", null, "To do, in order"), h("ol", null, steps.map((x) => h("li", null, dot(x.do))))], r.url && h("p", null, h("a", { href: r.url, target: "_blank", rel: "noopener noreferrer" }, "The campaign's page")))));
}

export const opportunities = {
  load: (look) => look("/api/view/opportunities"),
  draw(d, { redraw }) {
    const count = {};
    for (const r of d.campaigns) count[r.status] = (count[r.status] || 0) + 1;
    const shown = d.campaigns.filter((r) => !ui.only || r.status === ui.only), free = d.sources.filter((x) => x.can_be_packaged);
    const same = shared(d.campaigns);
    const tab = (id, name, n) => h("button", { class: "tab", "aria-pressed": String(ui.only === id), onclick: () => { ui.only = id; redraw(); } }, `${name} (${n})`);
    if (!d.campaigns.length && !d.sources.length) return empty("Nothing to rank yet", "Add a video, or import the campaigns that were researched. In a terminal:", h("div", { class: "command" }, h("code", null, "clipfactory operator import data/campaigns.json")));
    return [
      h("section", { class: "lead", key: "lead" }, h("h1", null, "Campaigns"), h("p", { class: "state" }, `Footage we may use comes first: ${many(free.length, "video")} free to use. Paid campaigns come after, and today ${count.ready || "none"} of ${d.campaigns_on_file} can be started.`)),
      d.sources.length > 0 && h("section", { key: "own" }, h("h2", null, "Our own footage"), h("ul", { class: "rows" }, d.sources.map((x) => h("li", { key: x.use_id }, h("div", null, h("h3", null, x.title), h("p", { class: "soft" }, x.can_be_packaged ? `Free to use. ${x.clips ? `${cap(many(x.clips, "clip"))} made.` : "No clip made yet."}` : "Something is in the way."), x.blocked_by.length > 0 && h("ul", { class: "problems" }, x.blocked_by.slice(0, 1).map(problem))), x.can_be_packaged && h("a", { class: "button plain", href: "#/sources" }, "Make clips"))))),
      h("section", { key: "campaigns" }, h("h2", null, "Paid campaigns"), h("p", { class: "narrow" }, "Ranked by a careful guess of what ten clips would bring, made from public figures. Your own time is left out and nobody promised these amounts. The study in docs/commercial advises against campaigns as a business; they are kept here as a record."), same && h("p", { class: "narrow after" }, h("strong", null, "Nearly all of them need this before anything else: "), dot(same)),
        d.campaigns.length ? [h("div", { class: "filter" }, tab(null, "All", d.campaigns.length), Object.keys(STATUS).filter((x) => count[x]).map((x) => tab(x, STATUS[x], count[x]))), h("ol", { class: "ranked" }, (ui.all ? shown : shown.slice(0, FIRST)).map((r) => campaign(r, same))), shown.length > FIRST && !ui.all && h("button", { class: "plain", onclick: () => { ui.all = true; redraw(); } }, `Show the other ${shown.length - FIRST}`), (ui.all || shown.length <= FIRST) && d.campaigns_on_file > d.campaigns.length && h("p", { class: "soft" }, `The best ${d.campaigns.length} of ${d.campaigns_on_file} on file.`)] : h("p", { class: "soft" }, "No campaign is on file.")),
    ];
  },
};
