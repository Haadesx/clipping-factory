// The line to the factory. It says when something happened; the page then reads again. It never invents a state:
// without a sign of life for a while the page says so, and says how old the picture is.

const QUIET_MS = 16000;

export class Live {
  constructor({ happened, pulse, state, signedOut, Source = window.EventSource }) {
    Object.assign(this, { happened, pulse, say: state, signedOut, Source });
    this.last = null;
    this.wait = 1000;
    this.state = "connecting";
    addEventListener("online", () => this.open());
    addEventListener("offline", () => this.set("offline"));
    document.addEventListener("visibilitychange", () => { if (!document.hidden && this.state !== "live") this.open(); });
  }

  set(state) {
    if (state !== this.state) this.say((this.state = state));
  }

  heard() {
    this.at = Date.now();
    this.wait = 1000;
    clearTimeout(this.watch);
    this.watch = setTimeout(() => { this.set("stale"); this.open(); }, QUIET_MS);
    this.set("live");
  }

  open() {
    this.close();
    const es = (this.es = new this.Source("/api/events" + (this.last === null ? "" : `?after=${this.last}`)));
    es.addEventListener("pulse", (e) => { this.heard(); this.pulse(JSON.parse(e.data)); });
    es.addEventListener("happened", (e) => {
      const event = JSON.parse(e.data);
      this.last = event.id;
      this.heard();
      this.happened(event);
    });
    es.addEventListener("signed-out", () => { this.close(); this.signedOut(); });
    es.onerror = () => {
      this.set(navigator.onLine === false ? "offline" : "reconnecting");
      es.close();                                    // we choose when to try again, and a refused try ends the built-in one for good
      clearTimeout(this.again);
      this.again = setTimeout(() => this.open(), this.wait);
      this.wait = Math.min(this.wait * 2, 30000);
    };
  }

  close() {
    clearTimeout(this.again);
    clearTimeout(this.watch);
    this.es?.close();
    this.es = null;
  }
}
