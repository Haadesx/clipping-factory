// View counts from a table (CSV). The table is read here so that he can say which column is what; the factory does the counting.
import { h } from "../dom.js";
import { change } from "../api.js";
import { field, sorry } from "../parts.js";
import { PLATFORM, cap, dot, many } from "../words.js";

const COUNTS = [["views", "Views", /^(views?|plays?|aufrufe|video views)$/i], ["qualified_views", "Views that get paid", /qualif|paid views|eligible/i], ["engaged_views", "Watched past the opening", /engaged/i], ["likes", "Likes", /^likes?$/i],
  ["comments", "Comments", /comments?/i], ["shares", "Shares", /^shares?$/i], ["avg_watch_s", "Average time watched", /av(era)?ge? .*(view|watch|duration)|avg_watch/i]];
const DAYS = [["%Y-%m-%d", "2026-12-24", /^\d{4}-\d\d?-\d\d?$/], ["%m/%d/%Y", "12/24/2026, month first", /^\d\d?\/\d\d?\/\d{4}$/], ["%d/%m/%Y", "24/12/2026, day first", /^(1[3-9]|2\d|3[01])\/\d\d?\/\d{4}$/], ["%d.%m.%Y", "24.12.2026", /^\d\d?\.\d\d?\.\d{4}$/], ["%b %d, %Y", "Dec 24, 2026", /^[A-Z][a-z]{2} \d\d?, \d{4}$/]];
const MOST = 2.5e6;
const ui = { file: null, head: [], rows: [], text: "", done: null, wrong: null };
let again = () => {};

/** Cells of a table, whatever separates them: commas, semicolons or tabs. */
export function cells(text) {
  const line = text.split(/\r?\n/, 1)[0], by = [",", ";", "\t"].map((c) => [line.split(c).length, c]).sort((a, b) => b[0] - a[0])[0][1];
  const rows = [];
  let row = [], cell = "", inside = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (inside) {
      if (c !== '"') cell += c; else if (text[i + 1] === '"') { cell += '"'; i++; } else inside = false;
    } else if (c === '"' && !cell) inside = true;
    else if (c === by) { row.push(cell); cell = ""; }
    else if (c === "\n") { row.push(cell.replace(/\r$/, "")); rows.push(row); row = []; cell = ""; }
    else cell += c;
  }
  if (cell || row.length) { row.push(cell); rows.push(row); }
  return rows.filter((r) => r.some((x) => x.trim()));
}
const back = (rows) => rows.map((r) => r.map((x) => (/[",\n\r]/.test(x) ? `"${x.replaceAll('"', '""')}"` : x)).join(",")).join("\n") + "\n";

async function read(file) {
  Object.assign(ui, { file: null, head: [], rows: [], text: "", done: null, wrong: null });
  if (!file) return again();
  const rows = cells((await file.text()).replace(/^\uFEFF/, "").replaceAll("\u0000", ""));
  if (file.size > MOST) ui.wrong = "This table is too big. Leave out what is older or not ours.";
  else if (rows.length < 2 || rows[0].length < 2) ui.wrong = "This does not look like a table with a heading and rows. Save it as CSV and choose it again.";
  else Object.assign(ui, { file: `${file.name}-${file.size}`, head: rows[0].map((x) => x.trim()), rows: rows.slice(1), text: back([rows[0].map((x) => x.trim()), ...rows.slice(1)]) });
  again();
}

const guess = (test) => ui.head.find((x) => test.test(x)) || "";
const columns = (name, found, none) => h("select", { name, key: `${ui.file}-${name}` }, h("option", { value: "", selected: !found }, none), ui.head.map((x) => h("option", { value: x, selected: x === found }, x)));

/** Left as it was means now, to the second: a post of this very minute is not younger than its counts. */
const read_at = (input) => (input.value === input.defaultValue ? new Date() : new Date(input.value));

async function send(e) {
  e.preventDefault();
  const d = new FormData(e.target), go = e.target.querySelector("button.main");
  const format = { name: "from the dashboard" }, p = d.get("platform");
  if (p.startsWith("col:")) format.platform_column = p.slice(4); else format.platform = p;
  format[d.get("holds")] = d.get("video");
  if (d.get("day")) Object.assign(format, { captured_at: d.get("day"), date_format: d.get("shape") });
  for (const [id] of COUNTS) if (d.get(id)) format[id] = d.get(id);
  go.disabled = true;
  try {
    if (!d.get("video")) throw Object.assign(new Error("Say which column tells the videos apart"), { fix: "Without it nobody knows whose views these are." });
    if (!d.get("day") && !d.get("at")) throw Object.assign(new Error("Say when these numbers were read"), { fix: "Choose a day, or the column that holds it." });
    const r = await change("/api/numbers", { text: ui.text, format, captured_at: d.get("day") ? null : read_at(e.target.elements.at).toISOString() });
    ui.done = r.data;
    again();
    scrollTo(0, 0);
  } catch (err) { sorry(err); } finally { go.disabled = false; }
}

function result(r) {
  return h("section", { class: "result", key: "result", role: "status" }, h("h2", null, r.added ? `${cap(many(r.added, "count"))} came in` : "Nothing new came in"), r.unchanged > 0 && h("p", null, `${cap(many(r.unchanged, "row"))} ${r.unchanged === 1 ? "was" : "were"} there already.`),
    r.unknown_videos.length > 0 && h("p", null, `${cap(many(r.unknown_videos.length, "video"))} ${r.unknown_videos.length === 1 ? "is" : "are"} not on record here: ${r.unknown_videos.slice(0, 6).join(", ")}${r.unknown_videos.length > 6 ? " and more" : ""}. If one is ours, say first that you posted it.`),
    r.problems.length > 0 && [h("h3", null, "Rows that could not be used"), h("ul", { class: "rows" }, r.problems.slice(0, 20).map((p) => h("li", null, h("div", null, `Row ${p.row}: ${dot(p.message)}`))))], r.notes.map((n) => h("p", { class: "soft" }, n)),
    h("p", null, h("a", { class: "button plain", href: "#/library" }, "See the clips")));
}

function mapping() {
  const link = guess(/link|url|permalink/i), id = guess(/video.?id|content.?id|^id$/i), ours = guess(/clip.?id/i), video = link || id || ours, day = guess(/^(date|day|datum|captured.?at)$/i);
  const at = ui.head.indexOf(day), some = day && ui.rows.map((r) => r[at]?.trim()).filter(Boolean), shape = (day && [DAYS[2], ...DAYS].find(([, , t]) => some.some((x) => t.test(x)) && (t !== DAYS[2][2] || some.some((x) => Number(x.split("/")[0]) > 12)))) || DAYS[0], where = guess(/^platform$/i);
  const today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  return h("form", { class: "mapping", key: ui.file, onsubmit: send }, h("section", null, h("h2", null, "Is this right?"), h("p", { class: "soft" }, `${cap(many(ui.rows.length, "row"))}. Every box names a column of your table. Leave out what it does not have.`),
    h("div", { class: "grid" }, field("From which app?", h("select", { name: "platform", key: `${ui.file}-platform` }, Object.entries(PLATFORM).map(([k, t]) => h("option", { value: k, selected: !where && k === "youtube" }, t)), ui.head.map((x) => h("option", { value: `col:${x}`, selected: x === where }, `The column “${x}” says it`)))),
      field("Which video is it?", columns("video", video, "Choose a column")), field("That column holds", h("select", { name: "holds", key: `${ui.file}-holds` }, [["url", "the link of the post"], ["video_id", "the app's own number for the video"], ["clip_id", "our clip id"]].map(([k, t]) => h("option", { value: k, selected: k === (link ? "url" : id ? "video_id" : ours ? "clip_id" : "url") }, t)))),
      field("When was it counted?", columns("day", day, "The table does not say")), field("Its dates look like", h("select", { name: "shape", key: `${ui.file}-shape` }, DAYS.map((x) => h("option", { value: x[0], selected: x === shape }, x[1])))), field("If the table does not say", h("input", { type: "datetime-local", name: "at", value: day ? "" : today })))),
  h("section", null, h("h2", null, "The counts"), h("div", { class: "grid" }, COUNTS.map(([k, t, test]) => field(t, columns(k, guess(test), "Not in the table"))))),
  h("section", null, h("h2", null, "The first rows"), h("div", { class: "scroll", tabindex: "0", role: "region", "aria-label": "The first rows of the table" }, h("table", null, h("thead", null, h("tr", null, ui.head.map((x) => h("th", { scope: "col" }, x)))), h("tbody", null, ui.rows.slice(0, 3).map((r) => h("tr", null, ui.head.map((_, i) => h("td", null, r[i] || "")))))))),
  h("button", { class: "main" }, "Bring them in"));
}

export const numbers = {
  load: async () => ({}),
  draw(_, redraw) {
    again = redraw;
    return [h("section", { class: "lead", key: "lead" }, h("p", null, h("a", { href: "#/library" }, "All approved clips")), h("h1", null, "Bring in view counts"), h("p", { class: "state" }, "Download the table of your videos from the app you posted on, or keep your own, and choose the file here. Choosing the same file twice changes nothing."),
      h("div", { class: "doing" }, h("label", { class: "button main file" }, ui.file ? "Choose another table" : "Choose the table", h("input", { type: "file", accept: ".csv,.tsv,.txt,text/csv", class: "hidden", onchange: (e) => read(e.target.files[0]) }))), ui.wrong && h("p", { class: "wrong", role: "alert" }, ui.wrong)),
    ui.done && result(ui.done), ui.file && !ui.done && mapping()];
  },
  leave() { Object.assign(ui, { file: null, head: [], rows: [], text: "", done: null, wrong: null }); },
};
