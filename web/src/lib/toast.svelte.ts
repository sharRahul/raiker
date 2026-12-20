/**
 * One short confirmation for the whole app, after a reference agent's dashboard
 * toast (`SystemActions.tsx`): a single message at a time, success or error,
 * cleared after four seconds. A newer message replaces the one showing, so a
 * burst of actions never stacks a pile the owner has to dismiss.
 *
 * Use it for the outcome of an action that leaves nothing on the page to read
 * ("Note restored", "Copied"). A failure the owner must act on stays inline
 * beside the control that failed; the toast only repeats what happened.
 */
export type ToastKind = "success" | "error";

/** One action a toast may offer, such as Undo. It closes the toast when run. */
export interface ToastAction {
  label: string;
  run: () => void | Promise<void>;
}

export interface Toast {
  id: number;
  message: string;
  kind: ToastKind;
  action?: ToastAction;
}

/** How long a toast stays, as the reference agent does. */
export const TOAST_MS = 4000;

export const toastState = $state<{ current: Toast | null }>({ current: null });

let nextId = 1;
let timer: ReturnType<typeof setTimeout> | null = null;

/** Show `message`, replacing any toast already showing. */
export function showToast(message: string, kind: ToastKind = "success", action?: ToastAction): void {
  if (timer) clearTimeout(timer);
  const toast: Toast = { id: nextId++, message, kind, ...(action ? { action } : {}) };
  toastState.current = toast;
  timer = setTimeout(() => {
    if (toastState.current?.id === toast.id) toastState.current = null;
    timer = null;
  }, TOAST_MS);
}

export function dismissToast(): void {
  if (timer) clearTimeout(timer);
  timer = null;
  toastState.current = null;
}

/** Run the showing toast's action, then close it. */
export async function runToastAction(): Promise<void> {
  const action = toastState.current?.action;
  dismissToast();
  if (action) await action.run();
}
