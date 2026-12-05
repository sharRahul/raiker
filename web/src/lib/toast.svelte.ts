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

export interface Toast {
  id: number;
  message: string;
  kind: ToastKind;
}

/** How long a toast stays, as the reference agent does. */
export const TOAST_MS = 4000;

export const toastState = $state<{ current: Toast | null }>({ current: null });

let nextId = 1;
let timer: ReturnType<typeof setTimeout> | null = null;

/** Show `message`, replacing any toast already showing. */
export function showToast(message: string, kind: ToastKind = "success"): void {
  if (timer) clearTimeout(timer);
  const toast = { id: nextId++, message, kind };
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
