import { afterEach, expect, it } from "vitest";
import { tick } from "svelte";
import { menuKeys } from "./menuKeys";

function build(html: string): HTMLElement {
  const menu = document.createElement("div");
  menu.setAttribute("role", "menu");
  menu.innerHTML = html;
  document.body.append(menu);
  return menu;
}
const key = (el: HTMLElement, k: string) => el.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, cancelable: true }));

afterEach(() => { document.body.innerHTML = ""; });

it("focuses the first enabled item and moves with arrows, Home and End", async () => {
  const menu = build(
    '<button role="menuitem" disabled>Off</button><button role="menuitem">A</button>' +
    '<button role="menuitem">B</button><button role="menuitem">C</button>',
  );
  const action = menuKeys(menu);
  await tick();
  const [a, b, c] = [...menu.querySelectorAll("button")].slice(1);
  expect(document.activeElement).toBe(a);
  key(menu, "ArrowDown"); expect(document.activeElement).toBe(b);
  key(menu, "End"); expect(document.activeElement).toBe(c);
  key(menu, "ArrowDown"); expect(document.activeElement).toBe(a);
  key(menu, "ArrowUp"); expect(document.activeElement).toBe(c);
  key(menu, "Home"); expect(document.activeElement).toBe(a);
  action.destroy();
  key(menu, "End"); expect(document.activeElement).toBe(a);
});

it("a radio menu opens on its checked choice", async () => {
  const menu = build(
    '<button role="menuitemradio" aria-checked="false">Ask</button>' +
    '<button role="menuitemradio" aria-checked="true">Auto</button>',
  );
  menuKeys(menu);
  await tick();
  expect(document.activeElement?.textContent).toBe("Auto");
});

it("Escape closes through onEscape and stops there", async () => {
  let closed = 0;
  const outer = { key: "" };
  document.addEventListener("keydown", (e) => { outer.key = e.key; });
  const menu = build('<button role="menuitem">A</button>');
  menuKeys(menu, { onEscape: () => { closed += 1; } });
  await tick();
  key(menu, "Escape");
  expect(closed).toBe(1);
  expect(outer.key).toBe("");
});

it("after Escape, focus returns to what opened the menu when the close left it nowhere", async () => {
  const opener = document.createElement("button");
  document.body.append(opener);
  opener.focus();
  const menu = build('<button role="menuitem">A</button>');
  menuKeys(menu, { onEscape: () => menu.remove() });
  await tick();
  expect(document.activeElement?.textContent).toBe("A");
  key(menu, "Escape");
  await tick();
  expect(document.activeElement).toBe(opener);
});
