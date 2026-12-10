(() => {
  function showLink() {
    const room = /^\/party\/(\d+)\/?$/.exec(location.pathname);
    const title = document.querySelector('[data-testid="party-tools-btn"], [data-testid="party-title-pill"]');
    const existing = document.getElementById("starboard-mosaic-link");
    if (!room || !title) { existing?.remove(); return; }
    if (existing?.dataset.party === room[1]) return;
    existing?.remove();
    const link = document.createElement("a");
    link.id = "starboard-mosaic-link";
    link.dataset.party = room[1];
    const query = new URLSearchParams(location.search);
    query.set("party", room[1]);
    link.href = "/mosaic-planner?" + query;
    link.textContent = "Mosaic planner";
    link.style.cssText = "color:var(--accent,#65e4ee);font:600 13px Inter,system-ui;margin-inline:8px;white-space:nowrap";
    title.after(link);
  }
  new MutationObserver(showLink).observe(document.documentElement, {childList: true, subtree: true});
  showLink();
})();
