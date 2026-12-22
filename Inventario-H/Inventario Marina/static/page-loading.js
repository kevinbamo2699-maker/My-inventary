(() => {
  const overlay = document.getElementById("page-loading-overlay");
  if (!overlay) return;

  document.addEventListener("click", (event) => {
    const target = event.target;
    if (!(target instanceof Element)) return;

    const link = target.closest("a[data-page-loading][href]");
    if (
      !link
      || event.defaultPrevented
      || event.button !== 0
      || event.ctrlKey
      || event.metaKey
      || event.shiftKey
      || event.altKey
      || link.hasAttribute("download")
      || (link.target && link.target !== "_self")
    ) {
      return;
    }

    const destination = new URL(link.href, window.location.href);
    if (
      destination.origin !== window.location.origin
      || (
        destination.pathname === window.location.pathname
        && destination.search === window.location.search
      )
    ) {
      return;
    }

    overlay.hidden = false;
  });

  window.addEventListener("pageshow", () => {
    overlay.hidden = true;
  });
})();
