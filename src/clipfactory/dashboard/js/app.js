// The frame around the pages: which page is open, who is signed in, whether the line to the factory is up.
import { h, patch } from "./dom.js";
import { look, me, session, signIn, signOut, wire } from "./api.js";
import { Live } from "./live.js";
import { field, mark, sheet, sorry } from "./parts.js";
import { timeOfDay } from "./words.js";
import { now } from "./views/now.js";
import { review } from "./views/review.js";
import { queue } from "./views/queue.js";
import { sources } from "./views/sources.js";
import { library } from "./views/library.js";
import { money } from "./views/money.js";
import { opportunities } from "./views/opportunities.js";
import { engine } from "./views/engine.js";
import { compare } from "./views/compare.js";
import { door } from "./views/door.js";

const PAGES = { now, review, queue, sources, library, compare, money, opportunities, engine };
const NAMES = { now: "Now", review: "Review", queue: "At work", sources: "Videos", library: "Approved", compare: "Compare", money: "Money", opportunities: "Campaigns", engine: "Machine" };
const LINE = { live: "Live", connecting: "Connecting", reconnecting: "Reconnecting", stale: "No sign of life", offline: "Offline" };
const FOOT = ["now", "review", "queue", "library"];

const $ = (id) => document.getElementById(id);
const place = () => {
  const [page, ...rest] = decodeURIComponent(location.hash.replace(/^#\/?/, "")).split("/");
  return { page: PAGES[page] ? page : "now", rest };
};

const state = { page: null, rest: [], data: null, extra: {}, line: "connecting", pulse: null, at: null, error: null };
let live = null, asked = 0, later = null;

// ---------------------------------------------------------------- reading and drawing
async function read() {
  const { page, rest } = place();
  const moved = page !== state.page || rest.join("/") !== state.rest.join("/");
  if (moved) {
    PAGES[state.page]?.leave?.();
    Object.assign(state, { page, rest, data: null, error: null });
    document.title = `${NAMES[page]} – Clipping factory`;
    draw();
    scrollTo(0, 0);
  }
  const mine = ++asked;
  try {
    const data = await PAGES[page].load(look, rest);
    if (mine !== asked) return;
    Object.assign(state, { data, at: Date.now() / 1000, error: null });
  } catch (e) {
    if (mine !== asked || e.status === 401) return;
    state.error = e;
  }
  draw();
  if (moved && state.data) $("view").focus({ preventScroll: true });
}

/** Many things can happen at once; one look afterwards is enough. */
function soon(ms = 250) {
  clearTimeout(later);
  later = setTimeout(read, ms);
}

function draw() {
  if (!me.role) return;
  const page = PAGES[state.page];
  document.body.dataset.page = state.page;
  document.body.toggleAttribute("data-judge", Boolean(page.judging?.(state.data)));
  frame();
  let body;
  if (state.data) body = page.draw(state.data, { pulse: state.pulse, rest: state.rest, redraw: draw, line: state.line });
  else if (state.error) body = h("section", { class: "empty", key: "error" }, h("h1", null, state.error.status ? "This page cannot be shown" : "The factory cannot be reached"), h("p", null, `${state.error.message} ${state.error.fix}`), h("button", { class: "main", onclick: read }, "Try again"));
  else body = h("section", { class: "loading", key: `loading-${state.page}`, "aria-busy": "true" }, h("p", null, "Reading…"));
  patch($("view"), body);
  page.drawn?.(state.data, state.rest);
}

function frame() {
  const link = (p) => h("a", { href: `#/${p}`, "aria-current": p === state.page ? "page" : null, key: p }, NAMES[p], p === "review" && state.extra.ready ? h("b", { "aria-label": `${state.extra.ready} waiting` }, state.extra.ready) : null);
  patch($("top"), h("a", { class: "name", href: "#/now" }, "Clipping factory"), h("nav", { class: "pages", "aria-label": "Pages" }, Object.keys(PAGES).map(link)),
    h("div", { class: "me" }, h("span", { class: `line ${state.line}`, title: "The connection to the factory" }, LINE[state.line]), h("button", { class: "quiet", onclick: settings, "aria-label": `Settings and sign-out, signed in as ${me.name}` }, me.name || "Settings")));
  patch($("foot"), FOOT.map(link), h("button", { class: FOOT.includes(state.page) ? "" : "on", onclick: more }, "More"));
  const old = state.at && !["live", "connecting"].includes(state.line);
  patch($("notice"), old ? h("p", null, mark("wait"), h("span", null, `${state.line === "offline" ? "This device is offline" : "The line to the factory is down"}. What you see is from ${timeOfDay(state.at)}. It reconnects by itself.`)) : null);
}

const more = () => {
  const go = sheet("More pages", h("ul", { class: "links" }, Object.keys(PAGES).filter((p) => !FOOT.includes(p)).map((p) => h("li", null, h("a", { href: `#/${p}`, onclick: () => document.querySelector("dialog")?.close() }, NAMES[p])))), { ok: "Close" });
  return go;
};

function settings() {
  const theme = document.documentElement.dataset.theme || "auto";
  const until = me.decide_until ? `You can decide until ${timeOfDay(me.decide_until)}. After that this browser may still look, and asks for the passphrase before it changes something.` : "This browser may look. It asks for the passphrase before it changes something.";
  sheet(me.name || "Settings", [h("p", null, until),
    h("fieldset", { class: "choice" }, h("legend", null, "Light in this room"), ["auto", "light", "dark"].map((t) => h("label", null, h("input", { type: "radio", name: "theme", value: t, checked: t === theme }), { auto: "As the device", light: "Light", dark: "Dark" }[t]))),
    h("button", { type: "button", class: "plain", onclick: async () => { try { await signOut(); } catch { /* already gone */ } document.querySelector("dialog")?.close(); out(); } }, "Sign out")], {
    ok: "Done",
    onok: (d) => {
      const t = d.get("theme");
      if (t === "auto") delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = t;
      try { if (t === "auto") localStorage.removeItem("theme"); else localStorage.setItem("theme", t); } catch { /* storage is off */ }
      return true;
    },
  });
}

// ---------------------------------------------------------------- signing in
function out() {
  Object.assign(me, { role: null, csrf: null, name: null });
  live?.close();
  PAGES[state.page]?.leave?.();
  Object.assign(state, { page: null, data: null });
  document.body.dataset.page = "door";
  document.body.removeAttribute("data-judge");
  for (const id of ["top", "foot", "notice"]) patch($(id));
  patch($("view"), door(me.passphrase_set, async (phrase) => { await signIn(phrase); start(); }));
  document.querySelector("#view input")?.focus();
}

const askPassphrase = () => sheet("Is it you?", [h("p", null, "Your sign-in is too old to change something. Type your passphrase to go on."),
  field("Passphrase", h("input", { type: "password", name: "phrase", required: true, autofocus: true, autocomplete: "current-password" }))], { ok: "Go on", onok: async (d) => { await signIn(d.get("phrase")); frame(); return true; } });

function start() {
  live?.close();
  live = new Live({
    happened: (e) => { if (!e.kind.startsWith("audit.sign")) soon(); },
    pulse: (p) => {
      const was = JSON.stringify(state.pulse?.doing?.map((d) => d.job));
      state.pulse = p;
      if (was !== undefined && was !== JSON.stringify(p.doing.map((d) => d.job))) soon();
      if (state.data && !document.hidden) draw();
    },
    state: (line) => {
      const back = line === "live" && !["live", "connecting"].includes(state.line);
      state.line = line;
      if (me.role) frame();
      if (back) soon(0);                             // something may have been missed
    },
    signedOut: out,
  });
  live.open();
  read();
}

wire({ askPassphrase, signedOut: out });
addEventListener("hashchange", () => me.role && read());
addEventListener("refresh", () => soon(0));
addEventListener("ready", (e) => { if (state.extra.ready !== e.detail) { state.extra.ready = e.detail; frame(); } });
document.addEventListener("keydown", (e) => {
  if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || document.querySelector("dialog[open]") || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) && e.target.type !== "range") return;
  PAGES[state.page]?.key?.(e, state.data);
});
setInterval(() => { if (me.role && !document.hidden && state.line !== "live") frame(); }, 30000);

try {
  await session();
  if (me.role) start(); else out();
} catch (e) {
  patch($("view"), h("section", { class: "empty" }, h("h1", null, "The factory cannot be reached"), h("p", null, `${e.message} ${e.fix}`), h("button", { class: "main", onclick: () => location.reload() }, "Try again")));
  if (e.status) sorry(e);
}
