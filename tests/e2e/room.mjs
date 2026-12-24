// Runs the dashboard's own modules in jsdom against a running server. jsdom has a DOM and events but no layout, no video
// and no EventSource, so those three are stood in for here; everything else is the real page and the real API.
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";
import path from "node:path";

const require = createRequire(process.env.JSDOM_FROM ? path.join(process.env.JSDOM_FROM, "x.js") : import.meta.url);
const { JSDOM } = require("jsdom");
export const base = process.env.BASE;
export const jar = { cookie: "" };
export const wait = (ms) => new Promise((r) => setTimeout(r, ms));
export const errors = [];

const http = async (url, init = {}) => {
  const headers = new Headers(init.headers);
  if (jar.cookie) headers.set("cookie", jar.cookie);
  if (init.method && init.method !== "GET") headers.set("origin", base);
  const r = await realFetch(new URL(url, base), { ...init, headers });
  for (const c of r.headers.getSetCookie()) jar.cookie = /max-age=0/i.test(c) ? "" : c.split(";")[0];
  return r;
};
const realFetch = globalThis.fetch;
const NodeEvent = globalThis.Event;

class Source extends EventTarget {
  constructor(url) {
    super();
    this.stop = new AbortController();
    this.run(url);
  }
  async run(url) {
    try {
      const r = await http(url, { signal: this.stop.signal });
      if (!r.ok) return this.onerror?.();
      let text = "";
      for await (const part of r.body.pipeThrough(new TextDecoderStream())) {
        text += part;
        const blocks = text.split("\n\n");
        text = blocks.pop();
        for (const b of blocks) {
          const type = /^event: (.*)$/m.exec(b)?.[1], data = /^data: (.*)$/m.exec(b)?.[1];
          if (type) this.dispatchEvent(Object.assign(new NodeEvent(type), { data }));
        }
      }
      this.onerror?.();
    } catch (e) { if (!this.stop.signal.aborted) { errors.push(String(e.stack)); this.onerror?.(); } }
  }
  close() { this.stop.abort(); }
}

export async function open(hash = "", { modules, phone = false } = {}) {
  const dom = new JSDOM(await (await http("/")).text(), { url: base + "/" + hash, pretendToBeVisual: true });
  const w = dom.window;
  for (const k of ["window", "document", "location", "Node", "Event", "CustomEvent", "FormData", "localStorage", "HTMLElement", "matchMedia", "scrollTo", "navigator"]) if (k !== "matchMedia" && k !== "scrollTo") Object.defineProperty(globalThis, k, { value: k === "window" ? w : w[k], configurable: true, writable: true });
  globalThis.addEventListener = w.addEventListener.bind(w);
  globalThis.dispatchEvent = w.dispatchEvent.bind(w);
  globalThis.scrollTo = () => {};
  globalThis.matchMedia = (q) => ({ matches: phone && q.includes("max-width: 760px") });
  globalThis.fetch = http;
  w.EventSource = Source;
  const D = w.HTMLDialogElement.prototype;
  D.showModal = function () { this.setAttribute("open", ""); };
  D.close = function () { this.removeAttribute("open"); this.dispatchEvent(new w.Event("close")); };
  const V = w.HTMLMediaElement.prototype;
  Object.defineProperty(V, "paused", { get() { return !this.going; } });
  V.play = async function () { this.going = true; this.dispatchEvent(new w.Event("play")); };
  V.pause = function () { this.going = false; this.dispatchEvent(new w.Event("pause")); };
  process.on("unhandledRejection", (e) => errors.push(String(e?.stack || e)));
  w.addEventListener("error", (e) => errors.push(String(e.error?.stack || e.message)));
  await import(pathToFileURL(path.join(modules, "js/app.js")));
  await until(() => document.querySelector("#view h1"));
  return dom;
}

export async function until(test, what = String(test), ms = 8000) {
  const end = Date.now() + ms;
  for (;;) {
    const x = test();
    if (x) return x;
    if (Date.now() > end) throw new Error(`waited in vain for ${what}\n${document.querySelector("#view")?.textContent.slice(0, 600)}\n${errors.join("\n")}`);
    await wait(30);
  }
}
export const $ = (s) => document.querySelector(s);
export const text = (s = "#view") => $(s)?.textContent.replace(/\s+/g, " ") ?? "";
export const button = (label, root = document) => [...root.querySelectorAll("button, a.button")].find((b) => b.textContent.trim().startsWith(label));
export const press = (key) => document.body.dispatchEvent(new window.KeyboardEvent("keydown", { key, bubbles: true, cancelable: true }));
export const type = (sel, value) => { const i = $(sel); i.value = value; i.dispatchEvent(new window.Event("input", { bubbles: true })); };
export const submit = (sel) => $(sel).dispatchEvent(new window.Event("submit", { bubbles: true, cancelable: true }));
export const choose = (label, root = document) => { const f = [...root.querySelectorAll("label.field")].find((x) => x.firstChild.textContent === label); assertField(f, label); return f.querySelector("input, select"); };
const assertField = (f, label) => { if (!f) throw new Error(`no field called ${label}`); };
/** jsdom has no way to pick a file by hand; this is what the page sees after somebody did. */
export const file = (input, name, body) => { Object.defineProperty(input, "files", { configurable: true, value: [{ name, size: body.length, text: async () => body }] }); input.dispatchEvent(new window.Event("change", { bubbles: true })); };
export const go = (hash) => { location.hash = hash; };
