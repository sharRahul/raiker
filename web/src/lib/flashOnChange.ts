/**
 * A record that changed while the page was open flashes once, so a status
 * that moved under the reader is noticed instead of silently rewritten.
 *
 * `use:flashOnChange={record.status}`: nothing on first render, then the
 * shared `motion-emphasis` animation each time the value changes. Reduced
 * motion is honoured by the global animation rule.
 */
export function flashOnChange(node: HTMLElement, value: unknown) {
  let last = value;
  const clear = () => node.classList.remove("motion-emphasis");
  node.addEventListener("animationend", clear);
  return {
    update(next: unknown) {
      if (next === last) return;
      last = next;
      node.classList.remove("motion-emphasis");
      // Restart the animation even if it is mid-run.
      void node.offsetWidth;
      node.classList.add("motion-emphasis");
    },
    destroy() {
      node.removeEventListener("animationend", clear);
    },
  };
}
