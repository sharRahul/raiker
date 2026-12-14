/**
 * The composer's rich layer: the draft as inert HTML for the backdrop behind
 * the textarea, with what the owner typed made legible as they type it —
 * `/command`, `@mention`, `inline code`, fenced code lines and links — plus an
 * optional ghost completion after the text.
 *
 * Every mark only tints a background. Nothing here may change a glyph's width
 * (no bold, no different font), because the backdrop must lay out exactly as
 * the textarea above it or every tint drifts off its text.
 */

const ESCAPES: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" };

function escapeHtml(text: string): string {
  return text.replace(/[&<>"]/g, (c) => ESCAPES[c] as string);
}

function markLine(line: string, first: boolean, last: boolean): string {
  let out = escapeHtml(line);
  // Placeholders keep later rules from matching inside an earlier mark.
  const held: string[] = [];
  const hold = (html: string) => `\u0000${held.push(html) - 1}\u0000`;
  out = out.replace(/`[^`\n]+`/g, (m) => hold(`<mark class="ref ref-code">${m}</mark>`));
  out = out.replace(/\bhttps?:\/\/[^\s<]+[^\s<.,;:!?)\]'"]/g, (m) => hold(`<mark class="ref ref-link">${m}</mark>`));
  // A finished reference (whitespace after it, or the line ends where more
  // text follows) is a chip; one still being typed is only tinted.
  const chip = (rest: string) => (/^\s/.test(rest) || (rest === "" && !last) ? " ref-chip" : "");
  if (first) out = out.replace(/^(\/[a-z][\w-]*)/i, (m) => hold(`<mark class="ref ref-command${chip(out.slice(m.length))}">${m}</mark>`));
  out = out.replace(/(^|[\s(])(@[\w./-]+)/g, (_m, lead: string, at: string, offset: number, whole: string) =>
    lead + hold(`<mark class="ref ref-mention${chip(whole.slice(offset + lead.length + at.length))}">${at}</mark>`));
  // The NUL delimiters are placeholders this function inserts itself; no input text carries them.
  // eslint-disable-next-line no-control-regex
  return out.replace(/\u0000(\d+)\u0000/g, (_m, i: string) => held[Number(i)] as string);
}

/** The backdrop HTML for `text`, with `ghost` (already-escaped-free text) after it. */
export function composerMarkup(text: string, ghost = ""): string {
  let inFence = false;
  const raw = text.split("\n");
  const lines = raw.map((line, index) => {
    const fence = /^\s*(```|~~~)/.test(line);
    if (fence || inFence) {
      if (fence) inFence = !inFence;
      return `<mark class="ref ref-fence">${escapeHtml(line) || " "}</mark>`;
    }
    return markLine(line, index === 0, index === raw.length - 1);
  });
  const tail = ghost === "" ? "" : `<span class="ghost">${escapeHtml(ghost)}</span>`;
  // A trailing newline in a textarea still takes a line; the mirror needs it too.
  return lines.join("\n") + tail + "​";
}

/**
 * The rest of an earlier prompt this draft is the start of, newest first, or
 * "" when there is none worth offering. Only a single-line draft of four or
 * more characters is completed, and never a command or a mention being typed
 * (those have their own menus).
 */
export function ghostCompletion(draft: string, earlier: readonly string[]): string {
  if (draft.length < 4 || draft.includes("\n") || /^[/@]/.test(draft) || /\s@[\w./-]*$/.test(draft)) return "";
  const lower = draft.toLowerCase();
  for (let i = earlier.length - 1; i >= 0; i -= 1) {
    const prompt = earlier[i] ?? "";
    if (prompt.length > draft.length && prompt.toLowerCase().startsWith(lower)) {
      const rest = prompt.slice(draft.length);
      const firstLine = rest.split("\n")[0] ?? "";
      return firstLine;
    }
  }
  return "";
}

/**
 * The span Backspace removes as one piece: a finished reference token — an
 * `@mention`, or a `/command` at the very start — and the one space after it,
 * when the caret sits right after that space. A token still being typed (no
 * space yet) edits a character at a time, so a typo can be fixed.
 */
export function atomicTokenBefore(text: string, caret: number): { start: number; end: number } | null {
  const before = text.slice(0, caret);
  const mention = /(^|[\s(])(@[\w./-]+) $/.exec(before);
  if (mention) return { start: caret - mention[2]!.length - 1, end: caret };
  const command = /^(\/[a-z][\w-]*) $/i.exec(before);
  if (command) return { start: 0, end: caret };
  return null;
}

/**
 * Every finished reference in `text` — an `@mention`, or a `/command` at the
 * very start, followed by whitespace — as the span a chip covers. A token
 * still being typed is not a chip yet, so it edits a character at a time.
 */
export function chipSpans(text: string): { start: number; end: number }[] {
  const spans: { start: number; end: number }[] = [];
  const command = /^\/[a-z][\w-]*(?=\s)/i.exec(text);
  if (command) spans.push({ start: 0, end: command[0].length });
  const mention = /(^|[\s(])(@[\w./-]+)(?=\s)/g;
  for (let m = mention.exec(text); m !== null; m = mention.exec(text)) {
    const start = m.index + (m[1] ?? "").length;
    spans.push({ start, end: start + (m[2] ?? "").length });
  }
  return spans.sort((a, b) => a.start - b.start);
}

/**
 * Where the caret goes when it moves from `caret` by one step in `direction`
 * and would land inside a chip: the chip's far edge, so a chip is crossed in
 * one press. Null when the step does not enter a chip.
 */
export function caretAcrossChip(text: string, caret: number, direction: -1 | 1): number | null {
  for (const span of chipSpans(text)) {
    if (direction === 1 && caret >= span.start && caret < span.end) return span.end;
    if (direction === -1 && caret > span.start && caret <= span.end) return span.start;
  }
  return null;
}

/** A caret placed strictly inside a chip, moved to the chip's nearer edge. */
export function caretOutOfChip(text: string, caret: number): number | null {
  for (const span of chipSpans(text)) {
    if (caret > span.start && caret < span.end) return caret - span.start <= span.end - caret ? span.start : span.end;
  }
  return null;
}
