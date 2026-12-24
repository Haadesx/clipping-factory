// Four kinds of money that are never added together, and what the work costs.
import { h } from "../dom.js";
import { act, field, sheet } from "../parts.js";
import { ago, cap, dot, length, many, money as usd } from "../words.js";

const KINDS = [["estimated", "A guess", "What the payer's rules would give for the views we know of."], ["pending", "Accepted", "A campaign took the clip. Nobody has said yet how much it pays."],
  ["approved", "Promised", "You read the amount on the payer's own page. It has not arrived."], ["received", "Received", "It arrived, and there is something to prove it."]];
const SOURCE = { electricity: "Electricity", api: "Paid writing help", ads: "Ads", campaign: "Campaign", retainer: "Retainer", revshare: "Share of revenue" };

const today = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);

/** One payment that is really there. Nothing else on this page counts as income. */
const arrived = (d) => sheet("Money arrived", [
  h("p", null, "Only for money that is on your account now, not for money somebody promised."),
  h("div", { class: "pair" }, field("How much, in dollars", h("input", { name: "amount", required: true, autofocus: true, inputmode: "decimal", autocomplete: "off", placeholder: "12.50" })), field("When", h("input", { name: "on", type: "date", value: today(), max: today() }))),
  field("Who paid?", h("input", { name: "source", required: true, autocomplete: "off", maxlength: 100 })),
  field("What proves it?", h("input", { name: "evidence", required: true, minlength: 3, autocomplete: "off", maxlength: 300 }), "The number of the payout, or the line on the statement. Never a card or account number."),
  d.clips.length > 0 && field("For which clip?", h("select", { name: "clip" }, h("option", { value: "" }, "Not for one clip"), d.clips.map((c) => h("option", { value: c.clip_id }, c.title || c.clip_id)))),
  field("Anything else?", h("input", { name: "note", autocomplete: "off", maxlength: 500 })),
], { yes: true, ok: "It is there", onok: async (f) => {
  const on = f.get("on"), amount = f.get("amount").trim().replace(",", ".");
  if (!/^\$?\d+(\.\d{1,2})?$/.test(amount)) throw new Error("Write the amount as 12.50");
  return act("/api/money/received", { amount, source: f.get("source").trim(), evidence: f.get("evidence").trim(), clip_id: f.get("clip") || null, on: on && on !== today() ? new Date(`${on}T12:00:00`).toISOString() : null, note: f.get("note").trim() || null }, "It is on record as income.", { quiet: true, pass: true });
} });

export const money = {
  load: (look) => look("/api/view/money"),
  draw(d) {
    const got = d.micros.received, c = d.costs, any = d.entries.length > 0;
    const known = c.cash_micros !== undefined;
    const rows = [
      ["Electricity", c.electricity_micros === null ? "Not known" : usd(c.electricity_micros), c.electricity_micros === null ? "Measure what the machine uses at the wall while it works, and write it in the settings file as pipeline.watts." : `${length(c.work_hours * 3600)} of work at ${c.assumes.watts} W and $${c.assumes.usd_per_kwh} a kWh.`],
      ["Paid writing help", usd(c.api_micros), c.api_micros ? "So far." : "Nothing was paid for."],
      ["Each video made", c.cash_micros_per_render ? usd(c.cash_micros_per_render) : c.renders ? "Not known" : "Nothing made yet", c.renders ? `${cap(many(c.renders, "video"))} made, ${d.approved_clips} approved.` : ""],
    ];
    return [
      h("section", { class: "lead", key: "lead" }, h("h1", null, got ? `${usd(got)} received` : "No money has come in"), h("p", { class: "state" }, got ? "Only received money is income. The other three columns are not." : any ? "There are amounts on the way, but none has arrived." : d.switch ? "Work for money is switched on. Nothing has been earned yet." : "Work for money is switched off, so nothing is expected. That is your switch, in the settings file: operator.commercial_activation."), h("div", { class: "doing" }, h("button", { class: "plain", onclick: () => arrived(d) }, "Money arrived"))),
      h("dl", { class: "purses", key: "purses" }, KINDS.map(([id, name, text]) => h("div", { class: id }, h("dt", null, name), h("dd", null, h("b", null, d.entries_per_kind[id] ? usd(d.micros[id]) : "None"), h("p", null, text))))),
      h("section", { key: "costs" }, h("h2", null, "What it costs"), h("table", { class: "plain-table" }, h("tbody", null, rows.map(([a, b, t]) => h("tr", null, h("th", { scope: "row" }, a), h("td", { class: "amount" }, b), h("td", { class: "soft" }, t))))), known && h("p", { class: "soft" }, "Your own time is not counted here.")),
      h("section", { key: "book" }, h("h2", null, "Every amount"), any ? h("table", { class: "book" }, h("thead", null, h("tr", null, ["When", "What", "From", "Amount", "Proof"].map((x) => h("th", { scope: "col" }, x)))), h("tbody", null, d.entries.map((e) => h("tr", null, h("td", null, ago(e.at)), h("td", null, KINDS.find((k) => k[0] === e.kind)?.[1] || cap(e.kind)), h("td", null, SOURCE[e.source] || cap(e.source)), h("td", { class: "amount" }, usd(e.micros)), h("td", null, e.evidence || dot(e.memo || "None needed yet"))))))
        : h("p", { class: "soft narrow" }, "Empty. A line appears when a campaign takes a post, when you read an amount on the payer's page, and when money arrives.")),
    ];
  },
};
