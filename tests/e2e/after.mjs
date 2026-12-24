// After the approval, on a phone: judge on the start page, post by hand, say where, bring in counts, record money, compare, change.
import assert from "node:assert/strict";
import { $, button, choose, errors, file, go, open, press, submit, text, type, until, wait } from "./room.mjs";

const say = (x) => console.log("ok", x);
const toastSays = (t) => until(() => text("#toasts").includes(t), `the message "${t}"`);
const quiet = async () => { document.querySelector("#toasts").replaceChildren(); await wait(50); };
let copied = null;

await open("", { modules: process.env.PAGES, phone: true });
Object.defineProperty(window.navigator, "clipboard", { configurable: true, value: { writeText: async (x) => { copied = x; } } });
type("#view input", process.env.PHRASE);
submit("#view form");

// ---- the first screen of a phone is a clip and its two answers
await until(() => $(".judge #stage video.on"), "a clip to judge");
assert.ok(document.body.hasAttribute("data-judge") && $("#foot a"), "the pages stay in reach");
assert.match(text(".judge .state"), /3 clips wait for your eyes/);
const before = text(".judge h1");
button("Reject").click();
await until(() => $("dialog[open]"));
$('dialog input[value="taste"]').checked = true;
submit("dialog form");
await toastSays("Rejected");
await until(() => /2 clips wait/.test(text(".judge .state")) && $("#stage video.on"), "the next one");
assert.equal(document.body.dataset.page, "now");
assert.ok(before);
await quiet();
await until(() => !button("Approve").disabled);
button("Approve").click();
await toastSays("Approved");
button("Undo").click();                              // at once, before the page has gone on
await toastSays("taken back");
await wait(1200);
assert.match(text(".judge .state"), /2 clips wait/);
assert.ok(!button("Approve").disabled, "a clip that waits again can be answered again");
await quiet();
button("Approve").click();
await toastSays("Approved");
await until(() => /1 clip waits/.test(text(".judge .state")));
say("on a phone the first screen judges one clip after the other");

// ---- everything for a post
go("#/library");
await until(() => button("Post it"));
location.hash = button("Post it").getAttribute("href");
await until(() => $(".kit .said"));
assert.match(text(".kit h2"), /For YouTube/);
[...document.querySelectorAll(".kit .copy button")][0].click();
await until(() => copied);
assert.equal(copied, text(".kit .said.big"));
await toastSays("Title copied");
const steps = document.querySelectorAll(".todo label").length;
assert.ok(steps > 6, "the checklist is there");
assert.match(text(".kit summary"), new RegExp(`${steps} to go`));
const box = $(".todo input");
box.checked = true;
box.dispatchEvent(new window.Event("change", { bubbles: true }));
await until(() => text(".kit summary").includes(`${steps - 1} to go`));
assert.ok([...document.querySelectorAll(".files a")].some((a) => a.getAttribute("download")?.endsWith(".mp4")));
say("the words, the files and the checklist are on one page");

button("I posted this").click();
await until(() => $("dialog[open]"));
type('dialog input[name="url"]', "https://example.com/not-there");
submit("dialog form");
await until(() => text("dialog .wrong").includes("not an https link to youtube"));
type('dialog input[name="url"]', "https://www.youtube.com/shorts/abcdefghijk");
submit("dialog form");
await toastSays("On record");
await until(() => $('.kit a[href="https://www.youtube.com/shorts/abcdefghijk"]'));
say("a wrong link is refused, the right one is on record");

// ---- counts from a table with semicolons
go("#/library/numbers");
await until(() => $('input[type="file"]'));
file($('input[type="file"]'), "x.csv", "just one line");
await until(() => text(".lead .wrong").includes("does not look like a table"));
file($('input[type="file"]'), "mine.csv", '\uFEFFVideo link;Title;Views;Likes\nhttps://youtu.be/abcdefghijk;"One; two";1234;56\nhttps://youtu.be/lmnopqrstuv;Other;9;1\n');
await until(() => $(".mapping"));
assert.equal(choose("Which video is it?").value, "Video link");
assert.equal(choose("Views").value, "Views");
assert.equal(choose("Likes").value, "Likes");
assert.equal(choose("Views that get paid").value, "");
assert.match(text(".mapping table"), /One; two/);
submit(".mapping");
await until(() => $(".result"));
assert.match(text(".result"), /1 count came in/i);
assert.match(text(".result"), /1 video is not on record here: lmnopqrstuv/i);
go("#/library");
await until(() => text().includes("1,234 views on YouTube"));
say("counts come in from a table, and what is unknown is said");

// ---- money
go("#/money");
await until(() => button("Money arrived"));
button("Money arrived").click();
await until(() => $("dialog[open]"));
type('dialog input[name="amount"]', "a lot");
type('dialog input[name="source"]', "campaign");
type('dialog input[name="evidence"]', "payout 81");
submit("dialog form");
await until(() => text("dialog .wrong").includes("12.50"));
type('dialog input[name="amount"]', "12.50");
submit("dialog form");
await until(() => text("#view h1").includes("$12.50 received"));
assert.match(text(".book"), /payout 81/);
say("money counts when it is there and proven");

// ---- which of two
await quiet();
go("#/compare");
await until(() => $(".either"));
assert.ok(!/score|passed|look “|method/i.test(text(".either")), "nothing says how they were made");
assert.equal(document.querySelectorAll(".either video").length, 2);
press("1");
await until(() => $(".film-box.playing"));
button("A is better").click();
await until(() => text(".lead .soft").startsWith("1 answer"));
assert.match(text(), /not enough clips yet/);
say("two clips are compared without a word about how they were made");

// ---- change one, and see later what was changed
go("#/now");
await until(() => $(".judge") && button("Change") && !button("Change").disabled);
await wait(300);
const id = $(".judge .look a").getAttribute("href").split("/").at(-1);
button("Change").click();
await until(() => $("dialog[open] .stepper"));
type('dialog input[name="heard"]', "weeks");
submit("dialog form");
await until(() => text("dialog .wrong").includes("Give both words"));
type('dialog input[name="right"]', "months");
type('dialog input[name="title"]', "A better title");
type('dialog input[name="note"]', "too plain");
submit("dialog form");
await toastSays("made again");
go(`#/review/${id}`);
await until(() => text().includes("is being made again"));
assert.match(document.querySelector(".facts").textContent, /What was changed \(1\)/);
assert.match(document.querySelector(".facts").textContent, /Title “A better title”, caption “weeks” to “months”/);
say("a change keeps who asked and what for");
assert.deepEqual(errors, []);
process.exit(0);
