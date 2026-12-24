// Views are functions from data to elements. `patch` changes the page to match, so a playing video, an open drawer and
// what is being typed survive a refresh. Text only ever becomes a text node: nothing from the server is read as HTML.

const SVG = "http://www.w3.org/2000/svg";
const ON = Symbol("handlers");

function dispatch(event) {
  const handler = event.currentTarget[ON]?.[event.type];
  if (handler) handler(event);
}

function listen(el, handlers) {
  const old = el[ON] || {};
  for (const type of Object.keys(old)) if (!handlers[type]) el.removeEventListener(type, dispatch);
  for (const type of Object.keys(handlers)) if (!old[type]) el.addEventListener(type, dispatch);
  el[ON] = handlers;
}

function build(el, props, children) {
  const handlers = {};
  for (const [name, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (name.startsWith("on")) handlers[name.slice(2)] = value;
    else if (name === "style") for (const [k, v] of Object.entries(value)) el.style.setProperty(k, v);
    else if (name === "key") el.setAttribute("data-key", value);
    else el.setAttribute(name, value === true ? "" : String(value));
  }
  listen(el, handlers);
  add(el, children);
  return el;
}

function add(el, children) {
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false || c === "") continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
}

export const h = (tag, props, ...children) => build(document.createElement(tag), props, children);
export const s = (tag, props, ...children) => build(document.createElementNS(SVG, tag), props, children);

const same = (a, b) => a.nodeType === b.nodeType && a.nodeName === b.nodeName && (a.nodeType !== 1 || a.getAttribute("data-key") === b.getAttribute("data-key"));
// What a person did to an element, which a refresh must not undo.
const THEIRS = { DETAILS: ["open"], INPUT: ["value", "checked"], TEXTAREA: ["value"], OPTION: ["selected"], DIALOG: ["open"] };

function change(from, to) {
  if (from.nodeType !== 1) {
    if (from.data !== to.data) from.data = to.data;
    return;
  }
  const keep = THEIRS[from.nodeName] || [];
  for (const { name } of [...from.attributes]) if (!to.hasAttribute(name) && !keep.includes(name)) from.removeAttribute(name);
  for (const { name, value } of [...to.attributes]) {
    if (from.getAttribute(name) === value || keep.includes(name)) continue;
    if (name === "style") from.style.cssText = value;    // setting the attribute itself is not allowed by our own policy
    else from.setAttribute(name, value);
  }
  listen(from, to[ON] || {});
  if (!from.hasAttribute("data-own")) patchChildren(from, to);
}

function patchChildren(from, to) {
  const keyed = new Map([...from.children].filter((c) => c.hasAttribute("data-key")).map((c) => [c.getAttribute("data-key"), c]));
  let at = from.firstChild;
  for (const next of [...to.childNodes]) {
    const key = next.nodeType === 1 ? next.getAttribute("data-key") : null;
    let mine = key ? keyed.get(key) : at;
    if (!key && mine && mine.nodeType === 1 && mine.hasAttribute("data-key")) mine = null;
    if (mine && same(mine, next)) {
      if (mine !== at) from.insertBefore(mine, at);
      else at = at.nextSibling;
      change(mine, next);
    } else {
      from.insertBefore(next, at);
    }
  }
  while (at) {
    const gone = at;
    at = at.nextSibling;
    gone.remove();
  }
}

/** Make the children of `root` look like `nodes`. */
export function patch(root, ...nodes) {
  const wanted = document.createElement(root.nodeName);
  add(wanted, nodes);
  patchChildren(root, wanted);
}
