/**
 * Undo for the changes a view makes to the draft, not the owner's typing.
 *
 * The browser's own undo covers what is typed (and what goes in through
 * `execCommand`), but a view that sets the draft — a starter, a recalled
 * prompt, a slash command or `@file` inserted from a menu, "Use as next
 * message" — replaces the text outside it, and Ctrl+Z then does nothing or
 * jumps somewhere older. This keeps those replacements on a small stack of
 * their own. Ctrl+Z takes one back only while the draft is still exactly what
 * the change left; once the owner types, the browser's undo is in charge again.
 *
 * A change to an empty draft is a send or a clear the owner asked for, not an
 * edit to take back, so it is not recorded.
 */
export interface DraftChange {
  readonly before: string;
  readonly after: string;
}

export class DraftUndo {
  private undoStack: DraftChange[] = [];
  private redoStack: DraftChange[] = [];
  private static readonly LIMIT = 50;

  /** The view replaced the draft. */
  record(before: string, after: string): void {
    if (before === after || after === "") return;
    this.undoStack.push({ before, after });
    if (this.undoStack.length > DraftUndo.LIMIT) this.undoStack.shift();
    this.redoStack = [];
  }

  /** The owner typed: what the view did is now behind native undo. */
  typed(): void {
    this.redoStack = [];
  }

  /** The text Ctrl+Z restores, or null to let the browser undo. */
  undo(current: string): string | null {
    const last = this.undoStack[this.undoStack.length - 1];
    if (!last || last.after !== current) return null;
    this.undoStack.pop();
    this.redoStack.push(last);
    return last.before;
  }

  /** The text Ctrl+Shift+Z (or Ctrl+Y) restores, or null to let the browser redo. */
  redo(current: string): string | null {
    const last = this.redoStack[this.redoStack.length - 1];
    if (!last || last.before !== current) return null;
    this.redoStack.pop();
    this.undoStack.push(last);
    return last.after;
  }
}
