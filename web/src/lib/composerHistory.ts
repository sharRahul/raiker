/**
 * Earlier prompts, recalled into the composer with the arrow keys.
 *
 * ArrowUp with the caret on the first line steps back through what was sent
 * in this conversation; ArrowDown on the last line steps forward, and past the
 * newest prompt it puts back the draft that was being written. Anything typed
 * into a recalled prompt makes it the draft again, so nothing is lost by
 * browsing.
 */
export class PromptHistory {
  private index = -1;
  private held = "";

  /** Forget where browsing was: a new draft, a send, a different conversation. */
  reset(): void {
    this.index = -1;
    this.held = "";
  }

  /**
   * Handle an arrow key. Returns the text to put in the composer, or null to
   * let the key do what it normally does (move the caret).
   */
  step(
    key: "ArrowUp" | "ArrowDown",
    prompts: readonly string[],
    draft: string,
    caret: { start: number; end: number },
  ): string | null {
    if (caret.start !== caret.end) return null;
    const sent = prompts.filter((prompt) => prompt.trim() !== "");
    if (sent.length === 0) return null;
    if (key === "ArrowUp") {
      if (draft.slice(0, caret.start).includes("\n")) return null;
      if (this.index === -1) {
        this.held = draft;
        this.index = sent.length;
      } else if (draft !== sent[this.index]) {
        // The recalled prompt was edited: it is the draft now.
        this.held = draft;
        this.index = sent.length;
      }
      if (this.index === 0) return null;
      this.index -= 1;
      return sent[this.index];
    }
    if (this.index === -1) return null;
    if (draft.slice(caret.end).includes("\n")) return null;
    if (draft !== sent[this.index]) {
      this.reset();
      return null;
    }
    this.index += 1;
    if (this.index >= sent.length) {
      const back = this.held;
      this.reset();
      return back;
    }
    return sent[this.index];
  }
}
