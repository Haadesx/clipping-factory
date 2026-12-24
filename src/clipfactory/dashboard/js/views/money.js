// Four kinds of money that are never added together, and what the work costs.
import { h } from "../dom.js";
import { ago, cap, dot, length, many, money as usd } from "../words.js";

const KINDS = [["estimated", "Estimated", "What a payer's rules would give for the views we know of. A guess."], ["pending", "Pending", "A campaign accepted the clip. Nobody has named an amount to pay."],
  ["approved", "Approved", "You read the amount on the payer's own page. It has not arrived."], ["received", "Received", "It arrived, and there is a statement to prove it."]];
const SOURCE = { electricity: "Electricity", api: "Language models", ads: "Ads", campaign: "Campaign", retainer: "Retainer", revshare: "Share of revenue" };

export const money = {
  load: (look) => look("/api/view/money"),
  draw(d) {
    const got = d.micros.received, c = d.costs, any = d.entries.length > 0;
    const known = c.cash_micros !== undefined;
    const rows = [
      ["Electricity", c.electricity_micros === null ? "Not known" : usd(c.electricity_micros), c.electricity_micros === null ? "Measure what the machine draws at the wall while it works, and put the number in the config as pipeline.watts." : `${length(c.work_hours * 3600)} of work at ${c.assumes.watts} W and $${c.assumes.usd_per_kwh} a kWh.`],
      ["Language models", usd(c.api_micros), c.api_micros ? "Paid calls so far." : "No paid call was made."],
      ["Each video made", c.cash_micros_per_render ? usd(c.cash_micros_per_render) : c.renders ? "Not known" : "Nothing made yet", c.renders ? `${cap(many(c.renders, "video"))} made, ${d.approved_clips} approved.` : ""],
    ];
    return [
      h("section", { class: "lead", key: "lead" }, h("h1", null, got ? `${usd(got)} received` : "No money has come in"), h("p", { class: "state" }, got ? "Only received money is income. The other three columns are not." : any ? "There are amounts on the way, but none has arrived." : d.switch ? "Work for money is switched on. Nothing has been earned yet." : "Work for money is switched off, so nothing is expected. That is your switch, in the config file: operator.commercial_activation.")),
      h("dl", { class: "purses", key: "purses" }, KINDS.map(([id, name, text]) => h("div", { class: id }, h("dt", null, name), h("dd", null, h("b", null, d.entries_per_kind[id] ? usd(d.micros[id]) : "None"), h("p", null, text))))),
      h("section", { key: "costs" }, h("h2", null, "What it costs"), h("table", { class: "plain-table" }, h("tbody", null, rows.map(([a, b, t]) => h("tr", null, h("th", { scope: "row" }, a), h("td", { class: "amount" }, b), h("td", { class: "soft" }, t))))), known && h("p", { class: "soft" }, "Your own time is not counted here.")),
      h("section", { key: "book" }, h("h2", null, "Every amount"), any ? h("table", { class: "book" }, h("thead", null, h("tr", null, ["When", "What", "From", "Amount", "Proof"].map((x) => h("th", { scope: "col" }, x)))), h("tbody", null, d.entries.map((e) => h("tr", null, h("td", null, ago(e.at)), h("td", null, cap(e.kind)), h("td", null, SOURCE[e.source] || cap(e.source)), h("td", { class: "amount" }, usd(e.micros)), h("td", null, e.evidence || dot(e.memo || "None needed yet"))))))
        : h("p", { class: "soft narrow" }, "Empty. A line appears when a post is handed in to a campaign, when a payer accepts it, when you read an amount on the payer's page, and when a payout statement is imported.")),
    ];
  },
};
