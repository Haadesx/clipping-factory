import { h } from "../dom.js";
import { dot } from "../words.js";

/** The sign-in page. */
export function door(isSet, enter) {
  if (!isSet) return h("section", { class: "door" }, h("h1", null, "Set a passphrase first"),
    h("p", null, "Nobody can sign in yet. In a terminal on the factory's machine, run this and choose a sentence you can remember:"), h("div", { class: "command" }, h("code", null, "clipfactory operator set-passphrase --name YOUR_NAME")),
    h("button", { class: "main", onclick: () => location.reload() }, "I have set it"));
  const wrong = h("p", { class: "wrong", role: "alert", hidden: true });
  return h("section", { class: "door" }, h("h1", null, "Clipping factory"),
    h("form", {
      onsubmit: async (e) => {
        e.preventDefault();
        const button = e.target.querySelector("button"), input = e.target.querySelector("input");
        button.disabled = true;
        wrong.hidden = true;
        try {
          await enter(input.value);
        } catch (err) {
          wrong.textContent = `${dot(err.message[0].toUpperCase() + err.message.slice(1))} ${err.fix}`;
          wrong.hidden = false;
          button.disabled = false;
          input.select();
        }
      },
    }, h("label", { class: "field" }, h("span", null, "Passphrase"), h("input", { type: "password", name: "phrase", required: true, autocomplete: "current-password" })), wrong, h("button", { class: "main" }, "Come in")),
    h("p", { class: "soft" }, "The same passphrase that approves clips in the terminal."));
}
