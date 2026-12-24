// Everything after a yes: post it by hand, say where, bring in what people watched.
import { h } from "../dom.js";
import { act, copyButton, empty, field, first, mark, problem, sheet, thumb, toast } from "../parts.js";
import { REASON, ago, cap, dot, length, many, platform } from "../words.js";
import { numbers } from "./numbers.js";

const POST = { claimed: "Being posted", uploading: "Being posted", posted: "Posted", failed: "Refused", uncertain: "Maybe posted; look at your channel" };
const ui = { all: false, no: false, ticked: new Set(), blocked: {} };
let again = () => {};

// ---------------------------------------------------------------- the list
function life(c) {
  const out = [];
  for (const p of c.posts) out.push(h("li", { class: p.state === "posted" ? "done" : "open" }, p.url ? h("a", { href: p.url, target: "_blank", rel: "noopener noreferrer" }, `${POST[p.state]} on ${platform(p.platform)}`) : `${POST[p.state]} on ${platform(p.platform)}`, p.at ? `, ${ago(p.at)}` : ""));
  for (const n of c.numbers) out.push(h("li", { class: "done" }, n.views === null ? `No view count from ${platform(n.platform)}` : `${n.views.toLocaleString("en-US")} views on ${platform(n.platform)}, counted ${ago(n.at)}`));
  if (c.posts.some((p) => p.state === "posted") && !c.numbers.length) out.push(h("li", { class: "open" }, "No views counted yet"));
  if (!c.posts.length) out.push(h("li", { class: "open" }, `Approved${c.approved_by ? ` by ${c.approved_by}` : ""}, ${ago(c.approved_at)}`));
  return h("ol", { class: "life" }, out);
}

const card = (c) => h("li", { key: c.clip_id }, h("a", { href: `#/library/${c.clip_id}`, class: "film", "aria-label": `Post ${c.title || "this clip"}` }, thumb(c, { width: 270, height: 480 }), h("span", { class: "len" }, length(c.seconds))),
  h("div", null, h("h3", null, c.title || "Untitled"), life(c), h("a", { class: `button small ${c.posts.length ? "plain" : "main"}`, href: `#/library/${c.clip_id}` }, c.posts.length ? "The post" : "Post it")));

const refusal = (c) => h("li", { key: c.clip_id }, h("div", null, h("h3", null, h("a", { href: `#/review/${c.clip_id}` }, c.title || "Untitled")), h("p", null, c.why_not.length ? c.why_not.map((x) => dot(REASON[x] || x)).join(" ") : "No reason was given."), c.note && h("p", null, `“${c.note}”`), h("p", { class: "soft" }, `${c.rejected_by || "Somebody"}, ${ago(c.rejected_at)}`)));

function shelf(d) {
  const open = d.clips.filter((c) => !c.posts.length), out = d.clips.filter((c) => c.posts.length);
  const [cards, more] = first(open, 6, ui.all, card, () => { ui.all = true; again(); });
  return [
    h("section", { class: "lead", key: "lead" }, h("h1", null, open.length ? `${many(open.length, "clip")} to post` : "Approved"), h("p", { class: "state" }, d.clips.length ? `You post by hand; everything you need is behind “Post it”. ${d.posted ? `${cap(many(d.posted, "clip"))} posted so far.` : "None is posted yet."}` : "Clips you approve are kept here."),
      d.posted > 0 && h("div", { class: "doing" }, h("a", { class: "button plain", href: "#/library/numbers" }, "Bring in view counts"))),
    open.length > 0 && h("section", { key: "open" }, h("ul", { class: "shelf" }, cards), more && h("p", { class: "after" }, more)),
    !d.clips.length && empty("Nothing is approved yet", "Watch the clips that wait for you. What you approve comes here, ready to post by hand.", h("a", { class: "button main", href: "#/review" }, "Go to Review")),
    out.length > 0 && h("section", { key: "out" }, h("h2", null, "Posted"), h("ul", { class: "shelf" }, out.map(card))),
    d.rejected.length > 0 && h("details", { key: "no", class: "said-no" }, h("summary", null, `${many(d.rejected.length, "clip")} you said no to`), h("ul", { class: "rows" }, d.rejected.map(refusal))),
  ];
}

// ---------------------------------------------------------------- one clip and all it takes to post it
const posted = (clip, kit) => sheet(`Posted on ${platform(kit.platform)}`, [
  field("Link of the post", h("input", { name: "url", type: "url", required: true, autofocus: true, autocomplete: "off", inputmode: "url", placeholder: "https://" }), "Open the post and copy its address. Views and money are matched by this link."),
  field("Who can see it", h("select", { name: "privacy" }, [["", "Not said"], ["public", "Everybody"], ["unlisted", "Whoever has the link"], ["private", "Only you"]].map(([v, t]) => h("option", { value: v }, t)))),
  field("When, if not just now", h("input", { name: "at", type: "datetime-local" })),
], { ok: "I posted this", yes: true, onok: async (d) => {
  const at = d.get("at") ? new Date(d.get("at")) : null;
  const r = await act(`/api/clips/${clip.clip_id}/posted`, { platform: kit.platform, url: d.get("url").trim(), privacy: d.get("privacy") || null, posted_at: at ? at.toISOString() : null }, null, { quiet: true, pass: true });
  toast(r.data.warnings?.length ? `On record. ${r.data.warnings.map(dot).join(" ")}` : "On record. It will not be posted twice.", { stay: r.data.warnings?.length ? 15000 : 6000 });
  return true;
} });

/** The export says for each platform whether the folder is there or what stands in the way. */
async function folder(clip, kit) {
  try {
    await act(`/api/clips/${clip.clip_id}/export`, { platform: kit.platform }, "The folder is ready.", { quiet: true, pass: true });
    delete ui.blocked[kit.text_hash];
  } catch (e) {
    ui.blocked[kit.text_hash] = e.reply?.blocked_by || [{ what: "folder", why: e.message, fix: e.fix }];
    again();
  }
}
const words = (clip, kit) => act(`/api/clips/${clip.clip_id}/text`, { platform: kit.platform, text_hash: kit.text_hash }, "These words are approved.");

const text = (what, value, big) => h("div", { class: "copy" }, h("div", { class: "head" }, h("h4", null, what), copyButton(value, what)), h("p", { class: big ? "said big" : "said" }, value));
const slug = (c) => (c.title || c.clip_id).replace(/[^\w -]+/g, "").trim() || c.clip_id;

/** The factory writes times for the whole world; he reads them on his own clock. */
const local = (x) => x.replace(/(\d{4}-\d\d-\d\d) (\d\d:\d\d) UTC/, (_, day, time) => new Date(`${day}T${time}:00Z`).toLocaleString("en-US", { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }));

function steps(kit) {
  const parts = [...new Set(kit.checklist.map((x) => x.part))];
  const tick = (id, on) => { on ? ui.ticked.add(id) : ui.ticked.delete(id); again(); };
  const left = kit.checklist.filter((x, i) => !ui.ticked.has(`${kit.text_hash}-${i}`)).length;
  return h("details", { key: "steps", open: true }, h("summary", null, left ? `Checklist, ${left} to go` : "Checklist, all done"), parts.map((p) => h("fieldset", { class: "todo", key: p }, h("legend", null, { Before: "Before you post", Post: "While you post", After: "After" }[p] || p),
    kit.checklist.map((x, i) => x.part === p && h("label", { key: `s${i}` }, h("input", { type: "checkbox", checked: ui.ticked.has(`${kit.text_hash}-${i}`), onchange: (e) => tick(`${kit.text_hash}-${i}`, e.target.checked) }), h("span", null, local(x.text)))))));
}

function kitOf(clip, kit) {
  const where = platform(kit.platform), stops = ui.blocked[kit.text_hash] || [];
  if (kit.post) return h("section", { class: "kit", key: kit.platform }, h("h2", null, where), h("p", null, mark("tick", { class: "inline" }), ` ${POST[kit.post.state]}${kit.post.at ? `, ${ago(kit.post.at)}` : ""}${kit.post.by ? `, said by ${kit.post.by}` : ""}. `, kit.post.url && h("a", { href: kit.post.url, target: "_blank", rel: "noopener noreferrer" }, "Open the post")),
    h("details", null, h("summary", null, "The words that went with it"), kit.title && text("Title", kit.title, true), text(kit.title ? "Description" : "Text", kit.text)));
  return h("section", { class: "kit", key: kit.platform }, h("h2", null, `For ${where}`),
    !kit.clip_approved && h("p", { class: "wrong" }, "This clip is not approved, so it must not go out yet. ", h("a", { href: `#/review/${clip.clip_id}` }, "Watch it")),
    kit.title && text("Title", kit.title, true), text(kit.title ? "Description" : "Text", kit.text),
    kit.notes.length > 0 && h("ul", { class: "notes" }, kit.notes.map((n) => h("li", null, dot(cap(n))))),
    kit.clip_approved && !kit.text_approved && h("div", { class: "ask" }, h("p", null, "These words are new since you approved the clip. Read them once more."), h("button", { class: "yes", onclick: () => words(clip, kit) }, mark("tick"), "The words are right")),
    stops.length > 0 && h("ul", { class: "problems" }, stops.map((b) => problem({ title: "The folder cannot be made yet", why: b.why, fix: b.fix }))),
    kit.folder ? [steps(kit), h("p", { class: "soft" }, "The same files are in a folder on the factory's machine, inside its data folder: ", h("code", null, kit.folder), " ", copyButton(kit.folder, "Folder"))]
      : kit.clip_approved && kit.text_approved && h("p", null, h("button", { class: "plain", onclick: () => folder(clip, kit) }, kit.stale ? "Make the folder again" : "Make the folder and the checklist")),
    h("div", { class: "answers" }, h("button", { class: "yes", onclick: () => posted(clip, kit) }, mark("tick"), "I posted this")));
}

function one(d) {
  return h("article", { class: "posting", key: d.clip_id }, h("div", { class: "seen", key: "seen" }, d.watch ? h("video", { src: d.watch, poster: d.thumbnail, controls: true, playsinline: true, preload: "metadata", "aria-label": d.title || "Clip" }) : h("div", { class: "blank" }, "The video is not there any more."),
    h("div", { class: "files" }, d.watch && h("a", { class: "button plain small", href: d.watch, download: `${slug(d)}.mp4` }, "Save the video"), d.thumbnail && h("a", { class: "button plain small", href: d.thumbnail, download: `${slug(d)}.jpg` }, "Save the picture"), d.srt && h("a", { class: "button plain small", href: d.srt, download: `${slug(d)}.srt` }, "Save the captions"))),
  h("div", { class: "side", key: "side" }, h("p", null, h("a", { href: "#/library" }, "All approved clips")), h("h1", null, d.title || "Untitled"), h("p", { class: "soft" }, `${length(d.seconds)}${d.source ? ` from “${d.source}”` : ""}${d.approved_by ? `, approved by ${d.approved_by}` : ""}.`),
    d.kits.length ? d.kits.map((k) => kitOf(d, k)) : h("p", null, "The words for the post are not written yet. They come by themselves once the clip has passed its check."),
    d.other_posts.map((p) => h("p", { key: p.platform }, `Also ${POST[p.state].toLowerCase()} on ${platform(p.platform)}.`))));
}

export const library = {
  async load(look, rest) {
    if (rest[0] === "numbers") return { numbers: await numbers.load(look) };
    return rest[0] ? { one: await look(`/api/view/post/${encodeURIComponent(rest[0])}`) } : look("/api/view/library");
  },
  draw(d, { redraw }) {
    again = redraw;
    return d.numbers ? numbers.draw(d.numbers, redraw) : d.one ? one(d.one) : shelf(d);
  },
  leave() { ui.blocked = {}; numbers.leave(); },
};
