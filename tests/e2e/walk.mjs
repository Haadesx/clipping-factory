// One evening with the factory: sign in, look around, answer clips, change one, pause, lose the line, sign out.
import assert from "node:assert/strict";
import { $, button, errors, go, jar, open, press, submit, text, type, until, wait } from "./room.mjs";

const say = (x) => console.log("ok", x);
const toastSays = (t) => until(() => text("#toasts").includes(t), `the message "${t}"`);
const post = (path, body, csrf) => fetch(path, { method: "POST", headers: { "content-type": "application/json", "x-csrf": csrf }, body: JSON.stringify(body) });

await open("", { modules: process.env.PAGES });
assert.match(text(), /Passphrase/);
assert.equal(text("#top"), "");
type("#view input", "not the right one");
submit("#view form");
await until(() => text("#view .wrong").includes("wrong"));
type("#view input", process.env.PHRASE);
submit("#view form");
await until(() => $(".bin"));
assert.match(text("#view h1"), /^2 clips wait for your eyes/);
await until(() => text("#top .line") === "Live");
say("signs in and shows what waits first");

for (const p of ["queue", "sources", "library", "compare", "money", "opportunities", "engine"]) {
  go(`#/${p}`);
  await until(() => document.body.dataset.page === p && $("#view h1"), p);
  assert.equal(document.querySelectorAll("#view h1").length, 1, `${p} has one heading`);
  assert.ok(!/undefined|NaN|\[object|null/.test(text()), `${p}: ${text().match(/.{30}(undefined|NaN|\[object|null).{30}/)?.[0]}`);
}
go("#/money");
await until(() => text("#view h1").includes("No money has come in"));
assert.equal([...document.querySelectorAll(".purses b")].map((b) => b.textContent).join(), "None,None,None,None");
say("every page opens, and money that does not exist is not a number");

// ---- approve with a key, take it back, approve again
go("#/review");
await until(() => $("#stage video.on"));
const playing = $("#stage video.on");
assert.ok($("#stage video.next"), "the next clip is fetched ahead");
press(" ");
await wait(1300);
assert.ok($("#stage").classList.contains("playing") && $("#play").dataset.on === "yes", "a refresh does not lose the playing state");
assert.equal($("#stage video.on"), playing, "a refresh does not touch the playing video");
press("a");
await until(() => $("#stage .circled"), "the mark on the picture");
await toastSays("Approved");
await until(() => text("#top .pages b") === "1", "one left");
button("Undo").click();
await toastSays("taken back");
await until(() => text("#top .pages b") === "2", "two again");
say("approves with one key and can take it back");

// ---- reject needs a reason
go("#/review");
await until(() => button("Reject") && !button("Reject").disabled);
await wait(900);
press("r");
await until(() => $("dialog[open]"));
submit("dialog form");
await until(() => text("dialog .wrong").includes("at least one reason"));
$('dialog input[value="other"]').checked = true;
submit("dialog form");
await until(() => text("dialog .wrong").includes("Say in a few words"));
$('dialog input[value="other"]').checked = false;
$('dialog input[value="audio"]').checked = true;
type('dialog input[name="note"]', "a hum all the way");
submit("dialog form");
await toastSays("Rejected");
await until(() => text("#top .pages b") === "1");
say("a rejection asks why");

// ---- change the other one
await until(() => button("Change") && !button("Change").disabled && $("#stage video.on"));
await wait(900);
button("Change").click();
await until(() => $("dialog[open] .stepper"));
submit("dialog form");
await until(() => text("dialog .wrong").includes("Nothing is changed yet"));
$("dialog select").value = $("dialog select").options[1].value;
submit("dialog form");
await toastSays("made again");
await until(() => $(".empty") && text(".empty").includes("seen them all"));
go("#/queue");
await until(() => text().includes("The factory is switched off."));
say("a change goes into the queue, and the queue says why nothing moves");

// ---- pause and go on
button("Pause everything").click();
await until(() => text(".lead").includes("Paused"));
button("Go on").click();
await until(() => !text(".lead").includes("Paused"));
go("#/library");
await until(() => text().includes("Clips you approve are kept here"));
assert.match(text(".said-no"), /The sound is bad\..*“a hum all the way”/);
say("pauses and goes on; the library knows the reasons");

// ---- something from outside shows by itself
const { csrf } = await (await fetch("/api/session")).json();
go("#/queue");
await until(() => button("Pause everything"));
await post("/api/pause", { kind: "all" }, csrf);
await until(() => text(".lead").includes("Paused"), "news over the live line");
await post("/api/resume", { kind: "all" }, csrf);
say("what happens elsewhere shows without a reload");

// ---- the line breaks
const works = globalThis.fetch;
globalThis.fetch = async () => { throw new TypeError("no network"); };
window.dispatchEvent(new window.Event("offline"));
await until(() => text("#notice").includes("What you see is from"));
dispatchEvent(new Event("refresh"));
await wait(500);
assert.ok($("#view h1"), "what was read stays on the page");
globalThis.fetch = works;
window.dispatchEvent(new window.Event("online"));
await until(() => text("#notice") === "" && text("#top .line") === "Live");
say("offline is said, and it comes back by itself");

// ---- the session ends on the server
await fetch("/api/session", { method: "DELETE", headers: { "content-type": "application/json", "x-csrf": csrf }, body: "{}" });
await until(() => text().includes("Passphrase") && text("#top") === "", "the door");
assert.equal(jar.cookie, "");
say("the door closes when the session ends");
assert.deepEqual(errors, []);
process.exit(0);
