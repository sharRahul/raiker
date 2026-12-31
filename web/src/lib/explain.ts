/**
 * An explanation kept behind an ⓘ (Svelte action: `use:explain`).
 *
 * The sentences under each heading filled the screen before the controls they
 * describe. They fold away, and a button beside the nearest heading, or beside
 * the field's own name, brings them back. The same at every window size.
 *
 * For explanations only. A warning, a consent, or a note on what leaves the
 * computer is read before acting, so it never uses this.
 */
/** A card whose name is not a heading marks it with `data-explain-host`. */
const HEADING = "h1, h2, h3, h4, [data-explain-host]";

interface Toggle {
  button: HTMLButtonElement;
  nodes: Set<HTMLElement>;
}
const toggles = new WeakMap<Element, Toggle>();
let nextId = 0;

/** The heading an explanation belongs to: the nearest one before it. */
export function headingFor(node: Element): Element | null {
  const name = node.previousElementSibling;
  if (node.localName === "small" && name?.localName === "span") return name;
  let from: Element | null = node;
  for (let up = 0; up < 3 && from !== null; up += 1) {
    for (let before = from.previousElementSibling; before !== null; before = before.previousElementSibling) {
      if (before.matches(HEADING)) return before;
      const inside = before.querySelectorAll(HEADING);
      if (inside.length > 0) return inside[inside.length - 1]!;
    }
    from = from.parentElement;
    if (from === null || from.matches("section, article, li, main")) return null;
  }
  return null;
}

function show(toggle: Toggle, open: boolean) {
  toggle.button.setAttribute("aria-expanded", String(open));
  for (const node of toggle.nodes) node.toggleAttribute("data-folded", !open);
}

export function explain(node: HTMLElement) {
  const heading = headingFor(node);
  let toggle = heading === null ? undefined : toggles.get(heading);
  if (toggle === undefined) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "explain-toggle";
    const about = heading?.textContent?.trim();
    // The button's name is not part of the heading's, nor of the field's.
    if (about && heading?.matches("h1, h2, h3, h4") && heading.childElementCount === 0) heading.setAttribute("aria-label", about);
    const field = heading?.closest("label")?.control;
    if (about && field && !field.hasAttribute("aria-label")) field.setAttribute("aria-label", about);
    button.setAttribute("aria-label", about ? `About ${about}` : "More about this");
    button.title = button.getAttribute("aria-label")!;
    const made: Toggle = { button, nodes: new Set() };
    button.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      show(made, button.getAttribute("aria-expanded") !== "true");
    });
    if (heading === null) node.before(button);
    else {
      heading.append(button);
      toggles.set(heading, made);
    }
    toggle = made;
  }
  const mine = toggle;
  node.id ||= `explained-${++nextId}`;
  mine.nodes.add(node);
  const name = () => mine.button.setAttribute("aria-controls", [...mine.nodes].map((one) => one.id).join(" "));
  name();
  show(mine, false);
  return {
    destroy: () => {
      mine.nodes.delete(node);
      name();
      if (mine.nodes.size > 0) return;
      mine.button.remove();
      if (heading !== null) toggles.delete(heading);
    },
  };
}
