// Pieces that more than one page uses.
import { h, s } from "./dom.js";
import { change } from "./api.js";
import { STAGE, REASON, cap, dot, length } from "./words.js";

// ---- marks, drawn as with a grease pencil
const PATHS = {
  tick: "M4 13.5c2.2 1.6 3.8 3.5 5 5.5C11.500 13.500 15.500 8.300 20 4.500",
  cross: "M5 5.500c4.600 4 9.200 8.600 14 13.500M19 4.500C14 9 9.500 13.800 5 19.500",
  arrow: "M4 12.500c5-.6 10-.7 15.500-.5M13.500 6c2.200 2 4.200 4 6 6-2 1.800-4 3.900-5.800 6",
  wait: "M12 4.500v8l5 3.200M12 3a9 9 0 1 0 .1 0",
  stop: "M12 4v10M12 18.800v.4",
  lock: "M6 11h12v9H6zM8.500 11V8a3.500 3.500 0 0 1 7 0v3",
  play: "M8 5.500v13l10.500-6.500z",
  pause: "M8 5.500v13M16 5.500v13",
  sound: "M4 9.500v5h3.500l5 4v-13l-5 4zM16 9c1.500 1.800 1.500 4.200 0 6M18.500 6.500c3 3.300 3 7.700 0 11",
  mute: "M4 9.500v5h3.500l5 4v-13l-5 4zM16.500 9.500l5 5M21.500 9.500l-5 5",
};
export const mark = (name, props = {}) => s("svg", { viewBox: "0 0 24 24", class: `mark ${props.class || ""}`, "aria-hidden": "true", fill: "none", stroke: "currentColor" }, s("path", { d: PATHS[name] }));

/** The circle an assistant editor draws around the take that will be printed. */
export const circled = () => s("svg", { viewBox: "0 0 300 300", class: "circled", "aria-hidden": "true", preserveAspectRatio: "none", fill: "none", "stroke-width": 9, "stroke-linecap": "round" },
  s("path", { pathLength: 1, d: "M196 26C122 8 42 44 24 118c-19 80 36 156 122 162 82 6 138-52 134-134C276 72 220 22 138 30c-22 2-42 9-58 20" }));
export const struck = () => s("svg", { viewBox: "0 0 300 300", class: "circled struck", "aria-hidden": "true", preserveAspectRatio: "none", fill: "none", "stroke-width": 9, "stroke-linecap": "round" },
  s("path", { pathLength: 1, d: "M44 40c72 66 144 140 214 222" }), s("path", { pathLength: 1, d: "M254 34C186 104 116 180 46 264" }));

// ---- messages at the foot of the page
export function toast(text, { undo, bad, stay = 6000 } = {}) {
  const box = document.getElementById("toasts");
  const gone = () => el.remove();
  const el = h("div", { class: bad ? "toast bad" : "toast", role: bad ? "alert" : "status" }, h("p", null, text),
    undo && h("button", { class: "quiet", onclick: () => { gone(); undo(); } }, "Undo"), h("button", { class: "quiet", "aria-label": "Close this message", onclick: gone }, mark("cross")));
  box.append(el);
  while (box.children.length > 3) box.firstChild.remove();
  setTimeout(gone, bad ? stay * 2 : stay);
}
export const sorry = (e) => toast(`${dot(e.message)} ${e.fix || ""}`, { bad: true });

/** Do something to the factory, say what came of it, and read the page again. */
export async function act(path, body, done, more = {}) {
  try {
    const reply = await change(path, body);
    if (done) toast(typeof done === "function" ? done(reply) : done, more);
    dispatchEvent(new Event("refresh"));
    return reply;
  } catch (e) {
    if (!more.quiet) sorry(e);
    if (more.pass) throw e;
    return null;
  }
}

// ---- a sheet that asks for something
export function sheet(title, body, { ok, danger, yes, aside, onok } = {}) {
  return new Promise((resolve) => {
    let result = null;
    const said = h("p", { class: "wrong", role: "alert", hidden: true });
    const close = () => el.close();
    const el = h("dialog", { class: aside ? "sheet aside" : "sheet", "aria-label": title, onclose: () => { el.remove(); resolve(result); }, onclick: (e) => { if (e.target === el) close(); } },
      h("form", {
        method: "dialog",
        onsubmit: async (e) => {
          e.preventDefault();
          const go = e.target.querySelector(".go");
          said.hidden = true;
          go.disabled = true;
          try {
            result = onok ? await onok(new FormData(e.target), e.target) : true;
            if (result !== false) close();
          } catch (err) {
            said.textContent = `${dot(err.message)} ${err.fix || ""}`;
            said.hidden = false;
          } finally {
            go.disabled = false;
          }
        },
      }, h("h2", null, title), h("div", { class: "inside" }, body), said,
      h("div", { class: "end" }, h("button", { type: "button", class: "plain", onclick: close }, "Cancel"), h("button", { type: "submit", class: danger ? "go no" : yes ? "go yes" : "go main" }, ok || "Save"))));
    document.body.append(el);
    el.showModal();
    el.querySelector("[autofocus]")?.focus();
  });
}

export const field = (label, control, help) => h("label", { class: "field" }, h("span", null, label), control, help && h("small", null, help));

// ---- the button that belongs to a problem
export function remedy(step) {
  const a = step.act;
  if (!a) return null;
  if (a.do === "command") return h("div", { class: "command" }, h("code", null, a.line), h("button", { class: "plain small", onclick: () => copy(a.line) }, "Copy"));
  const off = () => h("button", { class: "quiet", onclick: () => act("/api/dismiss", { id: a.id }, "Taken off the list. The file itself is untouched.") }, "Forget it");
  if (a.do === "dismiss") return off();
  if (a.do === "retry") return h("span", { class: "pairs" }, h("button", { class: "plain", onclick: () => act("/api/retry", { id: a.id }, "It is trying again.") }, "Try again"), a.dismiss && off());
  if (a.do === "confirm") return h("button", { class: "plain", onclick: () => confirmPermissions(a.ids) }, "Confirm the permission");
  if (a.do === "terms") return h("button", { class: "plain", onclick: () => acceptTerms(a.campaign) }, "I accepted the terms");
  if (a.do === "accept") return h("button", { class: "plain", onclick: () => acceptOnce(step) }, "Accept it");
  return null;
}

export async function copy(text, what = "") {
  try {
    await navigator.clipboard.writeText(text);
    toast(what ? `${what} copied.` : "Copied.");
  } catch {
    toast(`This browser does not let a page copy without HTTPS. Select it yourself: ${text}`, { bad: true, stay: 15000 });
  }
}
export const copyButton = (text, what) => h("button", { type: "button", class: "plain small", onclick: () => copy(text, what), "aria-label": `Copy the ${what.toLowerCase()}` }, "Copy");

/** The first few of a long list, and a button for the rest. */
export function first(items, n, open, draw, more) {
  const rest = items.length - n;
  return open || rest < 2 ? [items.map(draw), null] : [items.slice(0, n).map(draw), h("button", { class: "plain", onclick: more }, `Show the other ${rest}`)];
}

export const confirmPermissions = (ids, names = ids) => sheet(ids.length === 1 ? "Confirm this permission" : `Confirm ${ids.length} permissions`, [
  h("p", null, "You say that you read the proof today, and that it allows what the record says. Your name goes on record."),
  h("ul", { class: "names" }, names.slice(0, 12).map((n) => h("li", null, n)), names.length > 12 && h("li", null, `and ${names.length - 12} more`)),
  field("What did you read?", h("input", { name: "note", required: true, minlength: 3, autofocus: true, autocomplete: "off" }), "For example: the licence page, article 3."),
], { yes: true, ok: ids.length === 1 ? "Confirm" : `Confirm ${ids.length}`, onok: (d) => act("/api/permissions/confirm", { ids, note: d.get("note") }, ids.length === 1 ? "Permission confirmed." : `${ids.length} permissions confirmed.`, { quiet: true, pass: true }) });

const acceptTerms = (id) => sheet("Terms accepted", h("p", null, "You say that you read this campaign's terms and accepted them yourself, on the campaign's own site. The factory cannot do that for you."), {
  ok: "Record it", yes: true, onok: () => act("/api/terms", { campaign_id: id }, "Recorded.", { quiet: true, pass: true }) });

const acceptOnce = (step) => sheet("Accept this", [h("p", null, step.why), h("p", null, step.fix),
  field("Why is this all right?", h("input", { name: "reason", required: true, minlength: 3, autofocus: true, autocomplete: "off" }), "Kept on record with your name.")], {
  ok: "Accept", yes: true, onok: (d) => act("/api/exceptions", { rule: step.act.rule, subject: step.act.subject, reason: d.get("reason") }, "Accepted. The work goes on.", { quiet: true, pass: true }) });

export const problem = (p) => h("li", { class: "problem", key: `${p.title || p.what}|${p.why}` }, mark("stop", { class: "alarm" }),
  h("div", null, h("h3", null, p.title || cap(p.what)), h("p", null, dot(cap(p.why))), p.fix && (p.act?.do !== "command" || !p.fix.includes("clipfactory ")) ? h("p", { class: "fix" }, dot(cap(p.fix))) : null, p.go && h("p", null, h("a", { href: p.go[0] }, p.go[1])), remedy(p), p.also && remedy({ act: p.also })));

// ---- a job as a strip with one frame for each stage
export function strip(job, live) {
  const now = live?.doing?.find((d) => d.job === job.job_id);
  const stage = now?.stage ?? job.stage;
  const percent = now?.percent ?? job.percent;
  const at = job.stages.indexOf(stage);
  return h("ol", { class: "stages", "aria-label": stage ? `${STAGE[stage]}, ${percent ?? 0} percent` : "Not started" }, job.stages.map((name, i) => {
    const part = job.state === "done" || (at >= 0 && i < at) ? 100 : i === at ? percent ?? 0 : 0;
    return h("li", { class: i === at ? "now" : part === 100 ? "done" : "" }, h("span", { class: "bar" }, h("span", { style: { width: `${part}%` } })), h("small", null, STAGE[name]));
  }));
}

export const thumb = (c, props = {}) => (c.thumbnail ? h("img", { src: c.thumbnail, alt: "", loading: "lazy", decoding: "async", ...props }) : h("span", { class: "blank" }, "No picture yet"));

export const empty = (title, text, ...more) => h("div", { class: "empty" }, h("h3", null, title), h("p", null, text), more);
export const reasons = () => Object.entries(REASON);
export const about = (c) => [c.seconds && length(c.seconds), c.source && `from “${c.source}”`].filter(Boolean).join(" ");
