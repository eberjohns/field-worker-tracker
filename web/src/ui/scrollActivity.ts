// Shows an element's scrollbar while it scrolls (tokens.css: `[data-fw-scrolling]`). CSS alone can
// only react to hover and focus; a wheel or touch scroll without the pointer over the bar would
// otherwise move an invisible bar. One passive capturing listener for the whole app.

const HIDE_AFTER_MS = 900;

/** Install once at start-up. Returns a function that removes the listener (tests). */
export function installScrollActivity(doc: Document = document): () => void {
  const timers = new WeakMap<Element, ReturnType<typeof setTimeout>>();
  const onScroll = (e: Event) => {
    const el = e.target === doc ? doc.scrollingElement : (e.target as Element | null);
    if (!el || typeof (el as Element).setAttribute !== "function") return;
    el.setAttribute("data-fw-scrolling", "");
    const prev = timers.get(el);
    if (prev) clearTimeout(prev);
    timers.set(
      el,
      setTimeout(() => el.removeAttribute("data-fw-scrolling"), HIDE_AFTER_MS),
    );
  };
  doc.addEventListener("scroll", onScroll, { capture: true, passive: true });
  return () => doc.removeEventListener("scroll", onScroll, { capture: true });
}
