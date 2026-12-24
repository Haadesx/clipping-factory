// Which of two is better? Nothing on this page says how a clip was made, and the sides are mixed. Below: the test with 100 clips.
import { h } from "../dom.js";
import { change } from "../api.js";
import { act, empty, mark, sorry, toast } from "../parts.js";
import { cap, clock, many } from "../words.js";

const ui = { skip: [], busy: false };
const videos = () => [...document.querySelectorAll(".either video")];
const refresh = () => dispatchEvent(new Event("refresh"));

function play(i) {
  const all = videos(), v = all[i];
  if (!v) return;
  all.forEach((x, n) => { if (n !== i) x.pause(); });
  if (v.paused) v.play().catch(() => {}); else v.pause();
}
const state = () => videos().forEach((v) => v.parentNode.classList.toggle("playing", !v.paused));

async function choose(d, i) {
  if (ui.busy) return;
  ui.busy = true;
  try {
    await change("/api/prefer", { winner: d.pair[i].clip_id, loser: d.pair[1 - i].clip_id });
    toast("Noted.", { stay: 2000 });
  } catch (e) { sorry(e); } finally { ui.busy = false; }
  refresh();
}
const pass = (d) => { ui.skip.push(d.id); refresh(); };

function test(t) {
  const share = (have, need) => `${Math.min(have, need)} of ${need}`, ready = t.have >= t.need && t.have_plain >= t.need_plain;
  if (t.dealt) return h("section", { key: "test" }, h("h2", null, "The test with 100 clips"), h("p", { class: "narrow" }, "The clips are numbered and mixed. Give each of two people, who did not build this, the folder with the clips and one sheet. They rate alone: post it as it is, after a light fix, or not at all."),
    h("p", null, h("a", { class: "button main", href: "/api/rating-sheet.csv", download: "rating_sheet.csv" }, "Save the empty sheet")), h("p", { class: "soft" }, "The clips are on the factory's machine, inside its data folder: ", h("code", null, `${t.folder}/clips`)),
    h("p", { class: "narrow" }, h("strong", null, "Before you hand it over: "), "move the file ", h("code", null, "key.json"), " out of that folder. It says which clip is which. Put it back when both have finished."));
  return h("section", { key: "test" }, h("h2", null, "The test with 100 clips"), h("p", { class: "narrow" }, "Two people rate 100 clips that the factory chose, mixed with 30 that a simple rule picked by sound and picture alone. They do not know which is which. It answers one question: are the clips good enough to post as they are?"),
    h("ul", { class: "count" }, h("li", null, h("b", null, share(t.have, t.need)), " clips the factory chose"), h("li", null, h("b", null, share(t.have_plain, t.need_plain)), " clips picked by the simple rule"), h("li", null, h("b", null, share(t.recordings, 20)), " different videos they come from")),
    h("p", { class: "soft narrow" }, "Clips you changed by hand do not count here, because the test asks what the factory can do alone."),
    ready ? h("button", { class: "main", onclick: () => act("/api/rating-pack", {}, "The clips are dealt.") }, "Mix and number the clips") : h("p", null, "There are not enough clips yet. ", h("a", { href: "#/sources" }, "Make more")));
}

export const compare = {
  load: (look) => look(`/api/view/compare${ui.skip.length ? `?skip=${ui.skip.slice(-250).join(",")}` : ""}`),
  draw(d) {
    return [
      h("section", { class: "lead", key: "lead" }, h("h1", null, "Which is better?"), h("p", { class: "state" }, d.pair ? "Watch both, then say which one you would rather post. Go by your first feeling." : "Your answers show the factory what you like."), h("p", { class: "soft" }, `${d.answers ? `${cap(many(d.answers, "answer"))} so far.` : "No answer yet."}${d.pair && !d.blind ? " You have judged one of these before, so this answer is kept but does not teach." : ""}`)),
      d.pair ? h("section", { key: "pair" }, h("div", { class: "either" }, d.pair.map((c, i) => h("figure", { key: c.clip_id }, h("div", { class: "film-box" }, h("video", { src: c.watch, poster: c.thumbnail, playsinline: true, preload: "auto", tabindex: "-1", "aria-label": `Clip ${"AB"[i]}`, onclick: () => play(i), onplay: state, onpause: state }),
        h("button", { class: "big", "aria-label": `Play or stop clip ${"AB"[i]}`, onclick: () => play(i) }, mark("play"))), h("figcaption", null, `Clip ${"AB"[i]}, ${clock(c.seconds || 0)}`), h("button", { class: "plain", onclick: () => choose(d, i) }, `${"AB"[i]} is better`)))),
        h("p", { class: "after" }, h("button", { class: "quiet", onclick: () => pass(d) }, "About the same, show me others")))
        : empty(d.clips < 2 ? "Two clips are needed" : "You have compared them all", d.clips < 2 ? "Come back when a few clips are made." : "New pairs come with new clips.", ui.skip.length > 0 && h("button", { class: "plain", onclick: () => { ui.skip = []; refresh(); } }, "Show the skipped ones again")),
      test(d.test),
    ];
  },
  drawn: state,
  key(e, d) {
    if (!d?.pair) return;
    const does = { a: () => choose(d, 0), b: () => choose(d, 1), 1: () => play(0), 2: () => play(1), s: () => pass(d) }[e.key.toLowerCase()];
    if (does) { e.preventDefault(); does(); }
  },
  leave() { videos().forEach((v) => v.pause()); },
};
