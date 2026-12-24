// Runs before the page is painted, so a chosen theme does not flash.
(() => {
  try {
    const t = localStorage.getItem("theme");
    if (t === "light" || t === "dark") document.documentElement.dataset.theme = t;
  } catch { /* storage is off; the system's theme it is */ }
})();
