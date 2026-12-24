// Every video and what stands in its way. The permissions behind them have a page of their own.
import { h } from "../dom.js";
import { act, confirmPermissions, empty, field, first, mark, problem, sheet } from "../parts.js";
import { PERMISSION, ago, cap, dot, length, many, style } from "../words.js";

const ui = { tab: null, chosen: new Set(), find: "", all: false, allGrants: false };
const LOOKS = ["auto", "podcast_clean", "classroom_cards", "gaming_stack", "kinetic_bold", "documentary_subtle"];

const make = (s) => sheet(`Make clips from “${s.title}”`, [
  field("How many?", h("input", { type: "number", name: "clips", min: 1, max: 30, value: 3, required: true, autofocus: true }), "Fewer come out when the video has fewer good moments."),
  field("Look", h("select", { name: "style" }, LOOKS.map((x) => h("option", { value: x }, style(x))))),
  h("details", null, h("summary", null, "How are the moments chosen?"), h("div", { class: "choice many" }, [["auto", "The usual way: by what is said, seen and heard"], ["windows", "By a simple rule, without reading what is said. Only for comparing, see the Compare page"]].map(([v, t], i) => h("label", null, h("input", { type: "radio", name: "selector", value: v, checked: i === 0 }), t)))),
], { ok: "Make clips", onok: (d) => act("/api/run", { use_id: s.use_id, clips: Number(d.get("clips")), style: d.get("style"), selector: d.get("selector") }, "It is on the list.", { quiet: true, pass: true }) });

const bring = (d) => {
  const known = d.permissions.filter((g) => g.confirmed);
  return sheet("Add a video", [
    field("Where is the file?", h("input", { name: "path", required: true, autofocus: true, autocomplete: "off", autocapitalize: "off", spellcheck: "false" }), "The full path on the factory's machine. The original stays where it is."),
    known.length ? field("Which permission covers it?", h("select", { name: "grant" }, known.map((g) => h("option", { value: g.id }, `${g.owner}: ${PERMISSION[g.permission][0]}`)))) : h("p", { class: "wrong" }, "You have not confirmed a permission yet, so nothing can be added. ", h("a", { href: "#/sources/permissions", onclick: () => document.querySelector("dialog")?.close() }, "Confirm one first")),
    field("Title", h("input", { name: "title", autocomplete: "off" })), field("Kind", h("select", { name: "niche" }, ["", "podcast", "education", "gaming"].map((x) => h("option", { value: x }, x ? cap(x) : "Not said")))),
  ], { ok: "Add it", onok: async (f) => {
    const g = d.permissions.find((x) => x.id === f.get("grant"));
    if (!g) throw new Error("Choose a permission");
    return act("/api/add", { path: f.get("path").trim(), creator_id: g.creator_id, grant_id: g.id, title: f.get("title") || null, niche: f.get("niche") || null }, (r) => (r.state === "queued" ? "It is being copied and checked." : "Added. You can make clips from it now."), { quiet: true, pass: true }).finally(() => dispatchEvent(new Event("refresh")));
  } });
};

function proof(g) {
  return [h("p", null, PERMISSION[g.permission][1]), g.third_party && g.third_party !== "none" && h("p", null, `Things of others in it: ${dot(g.third_party)}`),
    g.restrictions.length > 0 && [h("h4", null, "Conditions"), h("ul", null, g.restrictions.map((r) => h("li", null, r)))],
    g.evidence.length ? [h("h4", null, "Proof"), h("ul", { class: "proof" }, g.evidence.map((e) => h("li", null, e.quote && h("blockquote", null, e.quote), h("p", null, e.url ? h("a", { href: e.url, target: "_blank", rel: "noopener noreferrer" }, new URL(e.url).hostname) : "Kept on file, no link", `, read ${e.on}.`), e.note && h("p", { class: "soft" }, e.note))))]
      : h("p", { class: "soft" }, g.permission === "owned" ? "No proof is needed for our own footage, only your word." : "There is no proof on file.")];
}

function video(s) {
  const n = Object.values(s.clips).reduce((a, b) => a + b, 0), wait = s.clips.awaiting_approval || 0;
  return h("li", { key: s.use_id, class: "video" }, h("div", { class: "head" }, h("div", null, h("h3", null, s.title), h("p", { class: "soft" }, `${length(s.seconds)}, ${n ? many(n, "clip") : "no clips yet"}`, wait ? [", ", h("a", { href: "#/review" }, `${wait} waiting for you`)] : "", ".")), s.can_make && h("button", { class: "plain small", onclick: () => make(s) }, n ? "Make more clips" : "Make clips")),
    s.can_make && !s.can_post && h("p", { class: "may part" }, mark("stop"), h("span", null, "Clips can be made, but not posted yet.")), s.blocks.length > 0 && h("ul", { class: "problems" }, s.blocks.map(problem)), s.soon.map((x) => h("p", { class: "soft" }, dot(cap(x)))),
    h("details", { key: "more" }, h("summary", null, "Whose it is"), h("p", null, `By ${s.owner}, added ${ago(s.at)}.`, s.url && [" ", h("a", { href: s.url, target: "_blank", rel: "noopener noreferrer" }, "The original")]), s.grant ? [h("h4", null, `${PERMISSION[s.grant.permission][0]}${s.grant.expires_on ? `, until ${s.grant.expires_on}` : ""}`), proof(s.grant)] : h("p", null, "There is no permission on file.")));
}

const tabs = (here) => h("nav", { class: "filter", key: "tabs", "aria-label": "Videos and permissions" }, [["#/sources", "Videos", !here], ["#/sources/permissions", "Permissions", here]].map(([to, t, on]) => h("a", { class: "button tab", href: to, "aria-current": on ? "page" : null }, t)));

function videos(d, redraw) {
  const hit = (s) => !ui.find || `${s.title} ${s.owner}`.toLowerCase().includes(ui.find.toLowerCase());
  const stop = d.sources.filter((s) => s.blocks.length && hit(s)), good = d.sources.filter((s) => !s.blocks.length && hit(s));
  const [rows, more] = first(good, 8, ui.all || ui.find, video, () => { ui.all = true; redraw(); });
  const free = d.sources.filter((s) => s.can_make && s.can_post).length;
  return [
    h("section", { class: "lead", key: "lead" }, h("h1", null, "Videos"), h("p", { class: "state" }, d.sources.length ? `${cap(many(d.sources.length, "video"))}, ${free === d.sources.length ? "all free to use" : `${free} free to use`}.` : "No video has been added yet."),
      h("div", { class: "doing" }, h("button", { class: "main", onclick: () => bring(d) }, "Add a video"))), tabs(false),
    !d.sources.length && empty("Two steps to a first clip", "Write down who made the video and what they allow, then add the video. In a terminal the first step is:", h("div", { class: "command" }, h("code", null, "clipfactory operator import rights.json"))),
    d.refused.length > 0 && h("section", { key: "files" }, h("h2", null, "Not added"), h("ul", { class: "problems" }, d.refused.map(problem))),
    d.sources.length > 8 && h("div", { class: "filter", key: "find" }, h("input", { type: "search", placeholder: "Find a video", "aria-label": "Find a video", oninput: (e) => { ui.find = e.target.value; redraw(); } })),
    stop.length > 0 && h("section", { key: "stop" }, h("h2", null, "Need something from you"), h("ul", { class: "videos" }, stop.map(video))),
    good.length > 0 && h("section", { key: "good" }, stop.length > 0 && h("h2", null, "Ready"), h("ul", { class: "videos" }, rows), more && h("p", { class: "after" }, more)),
    ui.find && !stop.length && !good.length && h("p", { class: "soft", key: "none" }, "No video by that name."),
  ];
}

function permissions(d, redraw) {
  const open = d.permissions.filter((g) => g.confirmable), used = d.permissions.filter((g) => g.used);
  ui.tab ??= open.length ? "open" : "used";
  ui.chosen = new Set([...ui.chosen].filter((id) => open.some((g) => g.id === id)));
  const hit = (g) => !ui.find || `${g.owner} ${g.id} ${PERMISSION[g.permission][0]}`.toLowerCase().includes(ui.find.toLowerCase());
  const pick = (id, on) => { on ? ui.chosen.add(id) : ui.chosen.delete(id); redraw(); };
  const tab = (id, name, n) => h("button", { class: "tab", "aria-pressed": String(ui.tab === id), onclick: () => { ui.tab = id; ui.allGrants = false; redraw(); } }, `${name} (${n})`);
  const row = (g) => h("li", { key: g.id }, g.confirmable ? h("input", { type: "checkbox", "aria-label": `Choose ${g.owner}`, onchange: (e) => pick(g.id, e.target.checked) }) : h("span", { class: "box" }, g.confirmed ? mark("tick") : null),
    h("details", null, h("summary", null, h("strong", null, g.owner), h("span", { class: `kind ${g.permission}` }, PERMISSION[g.permission][0]), h("span", { class: "soft" }, g.confirmed ? (g.check_due ? "Read too long ago" : "Confirmed") : g.confirmable ? "Not read yet" : "Nothing to confirm")), proof(g), g.confirmed && g.check_due && h("button", { class: "plain", onclick: () => confirmPermissions([g.id], [g.owner]) }, "I read it again")));
  const shown = { used, open, all: d.permissions }[ui.tab].filter(hit), [rows, more] = first(shown, 12, ui.allGrants || ui.find, row, () => { ui.allGrants = true; redraw(); });
  return [
    h("section", { class: "lead", key: "lead" }, h("h1", null, "Permissions"), h("p", { class: "state" }, open.length ? `${cap(many(open.length, "permission"))} ${open.length === 1 ? "waits" : "wait"} for you to read the proof. Read, tick the ones that hold, and confirm them together. You only need those you want to use.` : "You have read every permission that can be used.")), tabs(true),
    h("section", { class: "permissions", key: "permissions" },
      h("div", { class: "filter" }, tab("open", "To read", open.length), tab("used", "In use", used.length), tab("all", "All", d.permissions.length), h("input", { type: "search", placeholder: "Find an owner", "aria-label": "Find an owner", oninput: (e) => { ui.find = e.target.value; redraw(); } })),
      shown.length ? h("ul", { class: "grants" }, rows) : h("p", { class: "soft" }, ui.find ? "No owner by that name." : "Nothing here."), more && h("p", { class: "after" }, more),
      ui.chosen.size > 0 && h("div", { class: "bar-foot" }, h("span", null, `${many(ui.chosen.size, "permission")} chosen`), h("button", { class: "yes", onclick: () => { const g = open.filter((x) => ui.chosen.has(x.id)); confirmPermissions(g.map((x) => x.id), g.map((x) => x.owner)); } }, ui.chosen.size === 1 ? "Confirm it" : `Confirm ${ui.chosen.size} together`))),
  ];
}

export const sources = {
  load: (look) => look("/api/view/sources"),
  draw(d, { rest, redraw }) { return rest[0] === "permissions" ? permissions(d, redraw) : videos(d, redraw); },
  leave() { Object.assign(ui, { tab: null, find: "", all: false, allGrants: false }); ui.chosen.clear(); },
};
