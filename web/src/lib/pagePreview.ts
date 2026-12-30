/**
 * Which address Build's page preview may frame, decided in one place.
 *
 * Only a plain `http` page on this computer qualifies. Two rules keep the page
 * apart from Raiker:
 *
 * - It is framed under the *other* loopback name. A browser shares cookies
 *   between ports of one host, so a page at `127.0.0.1:5173` would be sent the
 *   session of a Raiker at `127.0.0.1:8765`. `localhost` is another site.
 * - Raiker's own port is refused under every loopback name.
 *
 * Opened from another device, "this computer" would be that device, so the
 * preview is offered only while Raiker itself is on a loopback address.
 */
const LOOPBACK = new Set(["127.0.0.1", "localhost", "[::1]", "0.0.0.0"]);

export type PreviewAddress =
  /** `shown` is what the owner typed, tidied; `frame` is what is loaded. */
  | { ok: true; shown: string; frame: string }
  | { ok: false; reason: string };

export function previewAddress(raw: string, page: { hostname: string; port: string }): PreviewAddress {
  if (!LOOPBACK.has(page.hostname)) {
    return { ok: false, reason: "Preview works on the computer Raiker runs on. Open Raiker there to use it." };
  }
  const typed = raw.trim();
  if (typed === "") return { ok: false, reason: "Enter the address your page runs at, such as localhost:5173." };
  const text = /^\d{2,5}(\/|$)/.test(typed) ? `localhost:${typed}` : typed;
  let url: URL;
  try {
    url = new URL(/^[a-z][a-z0-9+.-]*:\/\//i.test(text) ? text : `http://${text}`);
  } catch {
    return { ok: false, reason: "That is not an address. Try localhost:5173." };
  }
  if (url.protocol !== "http:" || !LOOPBACK.has(url.hostname) || url.username !== "" || url.password !== "") {
    return { ok: false, reason: "Preview shows only http pages running on this computer, such as localhost:5173." };
  }
  if ((url.port || "80") === (page.port || "80")) {
    return { ok: false, reason: "That is Raiker itself. Enter the address of the page you are building." };
  }
  const shown = new URL(url.href);
  shown.hostname = "localhost";
  const frame = new URL(url.href);
  frame.hostname = page.hostname === "localhost" ? "127.0.0.1" : "localhost";
  return { ok: true, shown: shown.href, frame: frame.href };
}

const KEY = "raiker.build.previewAddress";

export function rememberedPreview(repoId: string | null): string {
  try {
    return window.localStorage.getItem(`${KEY}.${repoId ?? "none"}`) ?? "";
  } catch {
    return "";
  }
}

export function rememberPreview(repoId: string | null, address: string): void {
  try {
    window.localStorage.setItem(`${KEY}.${repoId ?? "none"}`, address);
  } catch {
    // A blocked storage is a lost convenience, never a blocked preview.
  }
}
