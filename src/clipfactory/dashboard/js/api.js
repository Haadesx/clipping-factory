// Talking to the factory. One place knows about sessions, so no page has to.

export const me = { role: null, name: null, csrf: null, decide_until: null, passphrase_set: true };
let askPassphrase = async () => false;
let signedOut = () => {};

export function wire(hooks) {
  askPassphrase = hooks.askPassphrase;
  signedOut = hooks.signedOut;
}

export class Trouble extends Error {
  constructor(status, reply) {
    const b = reply?.blocked_by?.[0];
    super(b?.why || "The factory did not answer.");
    this.status = status;
    this.state = reply?.state || "offline";
    this.fix = b?.fix || "Check that the machine is on and connected, then try again.";
    this.reply = reply;
  }
}

async function call(method, path, body) {
  const headers = {};
  if (method !== "GET") Object.assign(headers, { "content-type": "application/json", "x-csrf": me.csrf || "" });
  let r;
  try {
    r = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body), credentials: "same-origin", cache: "no-store" });
  } catch {
    throw new Trouble(0, null);
  }
  let reply = null;
  try { reply = await r.json(); } catch { /* not ours: a proxy's page, say */ }
  if (r.ok) return reply;
  throw new Trouble(r.status, reply);
}

export async function look(path) {
  try {
    return await call("GET", path);
  } catch (e) {
    if (e.status === 401) signedOut();
    throw e;
  }
}

/** Change something. When the sign-in is too old it asks for the passphrase and goes on. */
export async function change(path, body, method = "POST") {
  try {
    return await call(method, path, body);
  } catch (e) {
    if (e.status === 401) signedOut();
    if (e.state !== "passphrase" || path === "/api/session" || !(await askPassphrase())) throw e;
    return call(method, path, body);
  }
}

export async function session() {
  return Object.assign(me, await call("GET", "/api/session"));
}

export async function signIn(passphrase) {
  return Object.assign(me, await call("POST", "/api/session", { passphrase }));
}

export async function signOut() {
  Object.assign(me, await call("DELETE", "/api/session", {}));
}
