/**
 * Raiker Notes — Obsidian syntax turned into something the app's safe Markdown
 * renderer can show, without ever emitting markup of its own.
 *
 * Wikilinks become in-app `#/notes?note=…` links (the renderer's `inAppLinks`
 * option allows only addresses inside this app), embeds become a labelled
 * link, and `#tags` become a search. Everything else is ordinary Markdown.
 */

export interface NoteLinkTarget {
  target: string;
  heading: string;
  alias: string;
  embed: boolean;
}

const WIKILINK = /(!?)\[\[([^[\]\n]+?)\]\]/g;
const TAG = /(^|\s)#([\p{L}\p{N}_][\p{L}\p{N}_/-]*)/gu;

export function parseLinkBody(body: string, embed = false): NoteLinkTarget {
  const [targetPart, alias = ""] = body.split("|", 2);
  const [target, heading = ""] = targetPart.split("#", 2);
  return { target: target.trim(), heading: heading.replace(/^\^/, "").trim(), alias: alias.trim(), embed };
}

/** Only the characters Markdown would read as syntax are escaped in link text. */
function linkText(text: string): string {
  return text.replace(/[[\]\\*_`]/g, (char) => `\\${char}`);
}

export function noteHref(target: string, heading = ""): string {
  const query = `note=${encodeURIComponent(target)}${heading ? `&heading=${encodeURIComponent(heading)}` : ""}`;
  return `#/notes?${query}`;
}

/** Note source → Markdown the app's renderer shows with working wikilinks. */
export function noteToMarkdown(source: string): string {
  const body = source.replace(/^---\n[\s\S]*?\n(---|\.\.\.)\n?/, "");
  const lines = body.split("\n");
  let fenced = false;
  return lines
    .map((line) => {
      if (/^\s*(```|~~~)/.test(line)) {
        fenced = !fenced;
        return line;
      }
      if (fenced) return line;
      return line
        .replace(/\s\^[A-Za-z0-9-]+\s*$/, "")
        .replace(WIKILINK, (_match, bang: string, inner: string) => {
          const link = parseLinkBody(inner, bang === "!");
          const shown = link.alias || (link.heading ? `${link.target} › ${link.heading}` : link.target) || link.heading;
          const label = link.embed ? `↳ ${shown}` : shown;
          return `[${linkText(label)}](${noteHref(link.target, link.heading)})`;
        })
        .replace(TAG, (match, lead: string, tag: string) =>
          // A tag needs one character that is not a digit (`#1984` is not a tag).
          /^[\p{N}/-]+$/u.test(tag) ? match : `${lead}[#${linkText(tag)}](#/notes?search=${encodeURIComponent(`tag:${tag}`)})`,
        );
    })
    .join("\n");
}

/** The `[[` the caret is inside, for suggestions: the text typed after it, or null. */
export function openLinkQuery(text: string, caret: number): { start: number; query: string } | null {
  const before = text.slice(0, caret);
  const start = before.lastIndexOf("[[");
  if (start < 0) return null;
  const typed = before.slice(start + 2);
  if (typed.includes("]]") || typed.includes("\n") || typed.length > 80) return null;
  return { start: start + 2, query: typed };
}

/** Names that match what was typed, best first: prefix, then word start, then anywhere. */
export function suggestNotes(names: string[], query: string, limit = 8): string[] {
  const wanted = query.trim().toLowerCase();
  const scored = names
    .map((name) => {
      const lower = name.toLowerCase();
      const rank = !wanted ? 3 : lower.startsWith(wanted) ? 0 : lower.includes(` ${wanted}`) || lower.includes(`/${wanted}`) ? 1 : lower.includes(wanted) ? 2 : -1;
      return { name, rank };
    })
    .filter((item) => item.rank >= 0)
    .sort((a, b) => a.rank - b.rank || a.name.length - b.name.length || a.name.localeCompare(b.name));
  return scored.slice(0, limit).map((item) => item.name);
}

/** Positions for a small radial local graph: the note at the centre, neighbours around it. */
export function radialLayout(
  centre: string,
  nodes: string[],
  size = 260,
): Record<string, { x: number; y: number }> {
  const half = size / 2;
  const others = nodes.filter((node) => node !== centre);
  const radius = half - 34;
  const placed: Record<string, { x: number; y: number }> = { [centre]: { x: half, y: half } };
  others.forEach((node, index) => {
    const angle = (2 * Math.PI * index) / Math.max(1, others.length) - Math.PI / 2;
    placed[node] = { x: half + radius * Math.cos(angle), y: half + radius * Math.sin(angle) };
  });
  return placed;
}

export interface GraphNode { path: string; name: string; links_in: number }
export interface GraphEdge { source: string; target: string }

/**
 * Notes follow-up — the whole-notebook graph, filtered for reading.
 *
 * Keeps notes whose name or folder matches `filter` (case-insensitive), drops
 * notes with no links unless `orphans`, and caps what is drawn at `limit`,
 * most-connected first, so a large notebook stays legible. Edges are kept
 * only between kept notes. `degree` counts links both ways.
 */
export function filterGraph(
  nodes: GraphNode[],
  edges: GraphEdge[],
  { filter = "", orphans = false, limit = 150 }: { filter?: string; orphans?: boolean; limit?: number } = {},
): { nodes: (GraphNode & { degree: number })[]; edges: GraphEdge[]; hidden: number } {
  const degree = new Map<string, number>();
  for (const edge of edges) {
    degree.set(edge.source, (degree.get(edge.source) ?? 0) + 1);
    degree.set(edge.target, (degree.get(edge.target) ?? 0) + 1);
  }
  const wanted = filter.trim().toLowerCase();
  const matching = nodes
    .map((node) => ({ ...node, degree: degree.get(node.path) ?? 0 }))
    .filter((node) => (orphans || node.degree > 0) && (!wanted || node.path.toLowerCase().includes(wanted)))
    .sort((a, b) => b.degree - a.degree || a.name.localeCompare(b.name));
  const kept = matching.slice(0, Math.max(1, limit));
  const keep = new Set(kept.map((node) => node.path));
  return {
    nodes: kept,
    edges: edges.filter((edge) => keep.has(edge.source) && keep.has(edge.target)),
    hidden: matching.length - kept.length,
  };
}

/**
 * Concentric rings for the full graph: the most-connected notes in the middle
 * ring, the rest outward. Deterministic, so a note stays where it was between
 * visits instead of drifting like a force layout.
 */
export function ringLayout(paths: string[], size = 640): Record<string, { x: number; y: number }> {
  const half = size / 2;
  const placed: Record<string, { x: number; y: number }> = {};
  if (paths.length === 1) return { [paths[0]]: { x: half, y: half } };
  let index = 0;
  let ring = 0;
  while (index < paths.length) {
    const radius = 40 + ring * 70;
    const capacity = Math.max(6, Math.floor((2 * Math.PI * radius) / 46));
    const members = paths.slice(index, index + capacity);
    members.forEach((path, slot) => {
      const angle = (2 * Math.PI * slot) / members.length - Math.PI / 2 + ring * 0.35;
      placed[path] = { x: half + radius * Math.cos(angle), y: half + radius * Math.sin(angle) };
    });
    index += members.length;
    ring += 1;
  }
  return placed;
}

/**
 * 2026-12-14 sweep — the view box that frames the placed notes. A fixed
 * 640×640 box drew a three-note graph a few pixels across, with labels too
 * small to read; this crops to the notes, with room for their labels, and
 * never zooms in past `minSpan` so one or two notes do not fill the frame.
 */
export function graphViewBox(placed: Record<string, { x: number; y: number }>, pad = 56, minSpan = 240): string {
  const points = Object.values(placed);
  if (points.length === 0) return "0 0 640 640";
  const xs = points.map((p) => p.x);
  const ys = points.map((p) => p.y);
  const cx = (Math.min(...xs) + Math.max(...xs)) / 2;
  const cy = (Math.min(...ys) + Math.max(...ys)) / 2;
  const span = Math.max(minSpan, Math.max(...xs) - Math.min(...xs) + pad * 2, Math.max(...ys) - Math.min(...ys) + pad * 2);
  const r = (n: number) => Math.round(n * 10) / 10;
  return `${r(cx - span / 2)} ${r(cy - span / 2)} ${r(span)} ${r(span)}`;
}

/** A name short enough to sit under a dot. The end is kept, since that is where similar names differ. */
export function graphLabel(name: string): string {
  return name.length <= 22 ? name : `${name.slice(0, 11).trimEnd()}…${name.slice(-9).trimStart()}`;
}

/**
 * The notes whose labels fit without touching a label already placed, in the
 * order given (most-linked first). The rest are named on hover, on focus and
 * in the list beside the graph. `full` is the one note drawn with its whole name.
 */
export function labelsThatFit(paths: { path: string; name: string }[], placed: Record<string, { x: number; y: number }>, full: string | null = null): Set<string> {
  const kept: { x: number; y: number; half: number }[] = [];
  const shown = new Set<string>();
  for (const { path, name } of paths) {
    const { x, y } = placed[path];
    const half = (path === full ? name : graphLabel(name)).length * 3.2;
    if (kept.some((other) => Math.abs(other.x - x) < other.half + half + 4 && Math.abs(other.y - y) < 14)) continue;
    kept.push({ x, y, half });
    shown.add(path);
  }
  return shown;
}

export interface PropertyRow { path: string; name: string; mtime: number; tags: string[]; properties: Record<string, unknown> }

/** A property value as one line of text: lists joined, empty as "". */
export function propertyText(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (Array.isArray(value)) return value.map((item) => propertyText(item)).join(", ");
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

/**
 * Notes follow-up — a Bases-style view: notes that have `filterKey` (and, when
 * `filterValue` is set, a value containing it, case-insensitive), sorted by
 * `sortKey` ("name", "modified" or a property). Numbers sort as numbers;
 * notes without the sort property go last in either direction.
 */
export function propertyView(
  rows: PropertyRow[],
  { filterKey = "", filterValue = "", sortKey = "name", descending = false }:
    { filterKey?: string; filterValue?: string; sortKey?: string; descending?: boolean } = {},
): PropertyRow[] {
  const wanted = filterValue.trim().toLowerCase();
  const kept = rows.filter((row) => {
    if (!filterKey) return true;
    if (!(filterKey in row.properties)) return false;
    return !wanted || propertyText(row.properties[filterKey]).toLowerCase().includes(wanted);
  });
  const valueOf = (row: PropertyRow): unknown =>
    sortKey === "name" ? row.name : sortKey === "modified" ? row.mtime : row.properties[sortKey];
  const direction = descending ? -1 : 1;
  return [...kept].sort((a, b) => {
    const left = valueOf(a);
    const right = valueOf(b);
    const missingLeft = left === undefined || left === null || left === "";
    const missingRight = right === undefined || right === null || right === "";
    if (missingLeft || missingRight) return missingLeft === missingRight ? a.name.localeCompare(b.name) : missingLeft ? 1 : -1;
    const order = typeof left === "number" && typeof right === "number"
      ? left - right
      : propertyText(left).localeCompare(propertyText(right), undefined, { numeric: true });
    return order * direction || a.name.localeCompare(b.name);
  });
}

// ── Canvas (JSON Canvas, https://jsoncanvas.org) ──────────────────────────
export type CanvasNode = {
  id: string;
  type: "text" | "file" | "link" | "group";
  x: number;
  y: number;
  width: number;
  height: number;
  text?: string;
  file?: string;
  url?: string;
  label?: string;
  [key: string]: unknown;
};
export type CanvasEdge = { id: string; fromNode: string; toNode: string; label?: string; [key: string]: unknown };
export type CanvasDoc = { nodes: CanvasNode[]; edges: CanvasEdge[]; [key: string]: unknown };

export const CANVAS_GRID = 20;
const snap = (value: number) => Math.round(value / CANVAS_GRID) * CANVAS_GRID;

export function canvasId(taken: Iterable<string>): string {
  const used = new Set(taken);
  for (;;) {
    const id = Math.random().toString(16).slice(2, 18).padEnd(16, "0");
    if (!used.has(id)) return id;
  }
}

function freeSpot(doc: CanvasDoc): { x: number; y: number } {
  if (doc.nodes.length === 0) return { x: 0, y: 0 };
  const right = Math.max(...doc.nodes.map((node) => node.x + node.width));
  const top = Math.min(...doc.nodes.map((node) => node.y));
  return { x: snap(right + 2 * CANVAS_GRID), y: snap(top) };
}

const ids = (doc: CanvasDoc) => [...doc.nodes.map((n) => n.id), ...doc.edges.map((e) => e.id)];

export function addTextCard(doc: CanvasDoc, text = ""): [CanvasDoc, string] {
  const id = canvasId(ids(doc));
  const node: CanvasNode = { id, type: "text", text, ...freeSpot(doc), width: 240, height: 120 };
  return [{ ...doc, nodes: [...doc.nodes, node] }, id];
}

export function addNoteCard(doc: CanvasDoc, file: string): [CanvasDoc, string] {
  const id = canvasId(ids(doc));
  const node: CanvasNode = { id, type: "file", file, ...freeSpot(doc), width: 260, height: 140 };
  return [{ ...doc, nodes: [...doc.nodes, node] }, id];
}

export function moveNode(doc: CanvasDoc, id: string, x: number, y: number): CanvasDoc {
  return { ...doc, nodes: doc.nodes.map((node) => (node.id === id ? { ...node, x: snap(x), y: snap(y) } : node)) };
}

export function editText(doc: CanvasDoc, id: string, text: string): CanvasDoc {
  return { ...doc, nodes: doc.nodes.map((node) => (node.id === id ? { ...node, text } : node)) };
}

/** Connect two cards once; a second connection between the same pair is ignored. */
export function connectNodes(doc: CanvasDoc, from: string, to: string): CanvasDoc {
  if (from === to || !doc.nodes.some((n) => n.id === from) || !doc.nodes.some((n) => n.id === to)) return doc;
  if (doc.edges.some((e) => (e.fromNode === from && e.toNode === to) || (e.fromNode === to && e.toNode === from))) return doc;
  return { ...doc, edges: [...doc.edges, { id: canvasId(ids(doc)), fromNode: from, toNode: to }] };
}

/** Remove a card and every connection that touches it. */
export function removeNode(doc: CanvasDoc, id: string): CanvasDoc {
  return {
    ...doc,
    nodes: doc.nodes.filter((node) => node.id !== id),
    edges: doc.edges.filter((edge) => edge.fromNode !== id && edge.toNode !== id),
  };
}

/** The drawn area, padded, with the offset that brings negative positions into view. */
export function canvasFrame(doc: CanvasDoc, pad = 2 * CANVAS_GRID) {
  if (doc.nodes.length === 0) return { left: 0, top: 0, width: 640, height: 320 };
  const left = Math.min(...doc.nodes.map((n) => n.x)) - pad;
  const top = Math.min(...doc.nodes.map((n) => n.y)) - pad;
  const right = Math.max(...doc.nodes.map((n) => n.x + n.width)) + pad;
  const bottom = Math.max(...doc.nodes.map((n) => n.y + n.height)) + pad;
  return { left, top, width: Math.max(640, right - left), height: Math.max(320, bottom - top) };
}

export function asCanvasDoc(value: unknown): CanvasDoc {
  const raw = (value && typeof value === "object" ? value : {}) as Record<string, unknown>;
  return {
    ...raw,
    nodes: Array.isArray(raw.nodes) ? (raw.nodes as CanvasNode[]) : [],
    edges: Array.isArray(raw.edges) ? (raw.edges as CanvasEdge[]) : [],
  };
}

/** A link card's address, only when it is http(s) or mailto; anything else renders as text. */
export function safeCanvasUrl(url: string | undefined): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    return ["http:", "https:", "mailto:"].includes(parsed.protocol) ? parsed.href : null;
  } catch {
    return null;
  }
}
