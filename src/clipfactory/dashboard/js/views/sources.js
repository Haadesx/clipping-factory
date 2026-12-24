// Every video, the permission behind it, and what stands in the way. Then the permissions a person still has to read.
import { h } from "../dom.js";
import { act, confirmPermissions, empty, field, mark, problem, sheet } from "../parts.js";
import { PERMISSION, ago, cap, dot, length, many, platform, style } from "../words.js";

const ui = { tab: null, chosen: new Set(), find: "" };
const LOOKS = ["auto", "podcast_clean", "classroom_cards", "gaming_stack", "kinetic_bold", "documentary_subtle"];

const make = (s) => sheet(`Make clips from “${s.title}”`, [
  field("How many?", h("input", { type: "number", name: "clips", min: 1, max: 30, value: 3, required: true, autofocus: true }), "Fewer than asked come out when the video has fewer good moments."),
  field("Look", h("select", { name: "style" }, LOOKS.map((x) => h("option", { value: x }, style(x))))),
], { ok: "Make clips", onok: (d) => act("/api/run", { use_id: s.use_id, clips: Number(d.get("clips")), style: d.get("style") }, "In the queue.", { quiet: true, pass: true }) });

const bring = (d) => {
  const known = d.permissions.filter((g) => g.confirmed);
  return sheet("Add a video", [
    field("Where is the file?", h("input", { name: "path", required: true, autofocus: true, autocomplete: "off", spellcheck: "false" }), "The full path on the factory's machine. The original stays where it is."),
    known.length ? field("Which permission covers it?", h("select", { name: "grant" }, known.map((g) => h("option", { value: g.id }, `${g.owner}: ${PERMISSION[g.permission][0]}`)))) : h("p", { class: "wrong" }, "No permission is confirmed yet, so nothing can be added. Confirm one first."),
    field("Title", h("input", { name: "title", autocomplete: "off" })), field("Kind", h("select", { name: "niche" }, ["", "podcast", "education", "gaming"].map((x) => h("option", { value: x }, x ? cap(x) : "Not said")))),
  ], { ok: "Add it", onok: async (f) => {
    const g = d.permissions.find((x) => x.id === f.get("grant"));
    if (!g) throw new Error("Choose a permission");
    return act("/api/add", { path: f.get("path"), creator_id: g.creator_id, grant_id: g.id, title: f.get("title") || null, niche: f.get("niche") || null }, (r) => (r.state === "queued" ? "It is being copied and checked." : "Added. You can make clips from it now."), { quiet: true, pass: true });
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
  const status = !s.can_make ? "Blocked" : !s.can_post ? "Clips can be made, not posted" : "May be used";
  return h("li", { key: s.use_id, class: "video" }, h("div", { class: "head" }, h("div", null, h("h3", null, s.title), h("p", { class: "soft" }, `${length(s.seconds)} by ${s.owner}, added ${ago(s.at)}.`)), s.can_make && h("button", { class: "plain", onclick: () => make(s) }, n ? "Make more clips" : "Make clips")),
    h("p", { class: `may ${s.can_make ? (s.can_post ? "good" : "part") : "bad"}` }, mark(s.can_make && s.can_post ? "tick" : "stop"), h("strong", null, status), s.grant ? h("span", null, `${PERMISSION[s.grant.permission][0]}${s.grant.expires_on ? `, until ${s.grant.expires_on}` : ""}`) : h("span", null, "No permission on file")),
    s.blocks.length > 0 && h("ul", { class: "problems" }, s.blocks.map(problem)), s.soon.map((x) => h("p", { class: "soft" }, dot(cap(x)))),
    h("p", { class: "soft" }, n ? [`${cap(many(n, "clip"))} so far`, wait ? [", ", h("a", { href: "#/review" }, `${wait} waiting for you`)] : "", "."] : "No clips yet."), s.grant && h("details", null, h("summary", null, "The permission"), proof(s.grant)));
}

export const sources = {
  load: (look) => look("/api/view/sources"),
  draw(d, { rest, redraw }) {
    const open = d.permissions.filter((g) => g.confirmable), used = d.permissions.filter((g) => g.used);
    if (rest[0] === "permissions" && !ui.tab) ui.tab = "open";
    ui.tab ??= "used";
    ui.chosen = new Set([...ui.chosen].filter((id) => open.some((g) => g.id === id)));
    const hit = (g) => !ui.find || `${g.owner} ${g.id} ${PERMISSION[g.permission][0]}`.toLowerCase().includes(ui.find.toLowerCase());
    const shown = { used, open, all: d.permissions }[ui.tab].filter(hit);
    const pick = (id, on) => { on ? ui.chosen.add(id) : ui.chosen.delete(id); redraw(); };
    const tab = (id, name, n) => h("button", { class: "tab", "aria-pressed": String(ui.tab === id), onclick: () => { ui.tab = id; redraw(); } }, `${name} (${n})`);
    return [
      h("section", { class: "lead", key: "lead" }, h("h1", null, "Sources"), h("p", { class: "state" }, d.sources.length ? `${cap(many(d.sources.length, "video"))}, ${d.sources.filter((s) => s.can_make && s.can_post).length} free to use.` : "No video has been added yet."),
        h("div", { class: "doing" }, h("button", { class: "main", onclick: () => bring(d) }, "Add a video"))),
      d.sources.length ? h("ul", { class: "videos", key: "videos" }, d.sources.map(video)) : empty("Two steps to a first clip", "Record who owns the footage and what they allow, then add the video under that permission. In a terminal the first step is:", h("div", { class: "command" }, h("code", null, "clipfactory operator import rights.json"))),
      d.refused_files.length > 0 && h("section", { key: "files" }, h("h2", null, "Files that cannot be used"), h("ul", { class: "problems" }, d.refused_files.map((q) => problem({ title: `“${q.file}”`, why: q.why, fix: q.fix, act: { do: "retry", id: q.id } })))),
      h("section", { class: "permissions", key: "permissions" }, h("h2", null, "Permissions"),
        h("p", { class: "narrow" }, "A permission counts only after a person has read its proof. Read, tick the ones that hold, and confirm them together."),
        h("div", { class: "filter" }, tab("used", "In use", used.length), tab("open", "To read", open.length), tab("all", "All", d.permissions.length), h("input", { type: "search", placeholder: "Find an owner", "aria-label": "Find an owner", oninput: (e) => { ui.find = e.target.value; redraw(); } })),
        shown.length ? h("ul", { class: "grants" }, shown.map((g) => h("li", { key: g.id }, g.confirmable ? h("input", { type: "checkbox", "aria-label": `Choose ${g.owner}`, onchange: (e) => pick(g.id, e.target.checked) }) : h("span", { class: "box" }, g.confirmed ? mark("tick") : null),
          h("details", null, h("summary", null, h("strong", null, g.owner), h("span", { class: `kind ${g.permission}` }, PERMISSION[g.permission][0]), h("span", { class: "soft" }, g.confirmed ? (g.check_due ? "Read too long ago" : "Confirmed") : g.confirmable ? "Not read yet" : "Nothing to confirm")), proof(g), g.confirmed && g.check_due && h("button", { class: "plain", onclick: () => confirmPermissions([g.id], [g.owner]) }, "I read it again")))))
          : h("p", { class: "soft" }, ui.find ? "No owner by that name." : "Nothing here."),
        ui.chosen.size > 0 && h("div", { class: "bar-foot" }, h("span", null, `${many(ui.chosen.size, "permission")} chosen`), h("button", { class: "yes", onclick: () => { const g = open.filter((x) => ui.chosen.has(x.id)); confirmPermissions(g.map((x) => x.id), g.map((x) => x.owner)); } }, ui.chosen.size === 1 ? "Confirm it" : `Confirm ${ui.chosen.size} together`))),
    ];
  },
  leave() { ui.tab = null; ui.find = ""; ui.chosen.clear(); },
};
