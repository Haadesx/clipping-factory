import { h } from "../dom.js";
import { empty, thumb } from "../parts.js";
import { REASON, ago, cap, dot, length, many, platform } from "../words.js";

const POST = { claimed: "Being posted", uploading: "Uploading", posted: "Posted", failed: "The platform refused it", uncertain: "May be posted; look at the channel" };

function life(c) {
  const out = [h("li", { class: "done" }, `Approved${c.approved_by ? ` by ${c.approved_by}` : ""}, ${ago(c.approved_at)}`)];
  if (c.folders.length) out.push(h("li", { class: "done" }, `Folder ready for ${c.folders.map(platform).join(", ")}`));
  for (const p of c.posts) out.push(h("li", { class: p.state === "posted" ? "done" : "open" }, p.url ? h("a", { href: p.url, target: "_blank", rel: "noopener noreferrer" }, `${POST[p.state]} on ${platform(p.platform)}`) : `${POST[p.state]} on ${platform(p.platform)}`, p.at ? `, ${ago(p.at)}` : ""));
  if (!c.posts.length) out.push(h("li", { class: "open" }, "Not posted yet"));
  for (const n of c.numbers) out.push(h("li", { class: "done" }, n.views === null ? `No view count from ${platform(n.platform)}` : `${n.views.toLocaleString("en-US")} views on ${platform(n.platform)}, counted ${ago(n.at)}`));
  if (c.posts.some((p) => p.state === "posted") && !c.numbers.length) out.push(h("li", { class: "open" }, "No numbers imported yet"));
  return h("ol", { class: "life" }, out);
}

export const library = {
  load: (look) => look("/api/view/library"),
  draw(d) {
    const posted = d.clips.filter((c) => c.posts.some((p) => p.state === "posted")).length;
    return [
      h("section", { class: "lead", key: "lead" }, h("h1", null, "Library"), h("p", { class: "state" }, d.clips.length ? `${cap(many(d.clips.length, "clip"))} approved, ${posted} posted.` : "Clips you approve are kept here.")),
      d.clips.length ? h("ul", { class: "shelf", key: "shelf" }, d.clips.map((c) => h("li", { key: c.clip_id }, h("a", { href: `#/review/${c.clip_id}`, class: "film", "aria-label": `Watch ${c.title || "this clip"}` }, thumb(c, { width: 270, height: 480 }), h("span", { class: "len" }, length(c.seconds))), h("div", null, h("h3", null, c.title || "Untitled"), life(c), c.watch && h("a", { class: "button plain small", href: c.watch, download: `${(c.title || c.clip_id).replace(/[^\w -]+/g, "").trim() || c.clip_id}.mp4` }, "Save the video")))))
        : empty("Nothing is approved yet", "Watch the clips that wait for you. What you approve comes here, ready to post by hand.", h("a", { class: "button main", href: "#/review" }, "Go to Review")),
      d.rejected.length > 0 && h("details", { key: "no", class: "said-no" }, h("summary", null, `${many(d.rejected.length, "clip")} you said no to`), h("ul", { class: "rows" }, d.rejected.map((c) => h("li", { key: c.clip_id }, h("div", null, h("h3", null, h("a", { href: `#/review/${c.clip_id}` }, c.title || "Untitled")), h("p", { class: "soft" }, `${dot((c.note || "No reason on record").split("; ").map((x) => REASON[x] || x).join(". "))} ${cap(ago(c.rejected_at))}.`)))))),
    ];
  },
};
