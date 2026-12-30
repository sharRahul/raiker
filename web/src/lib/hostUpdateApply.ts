import { api } from "./api";
import type { UpdateStatusView } from "./apiTypes";
import { quitDesktopForUpdate } from "./desktopShell";
import { failure } from "./errorCopy";

export interface ApplyOutcome {
  message: string;
  /** The update would interrupt work: ask once more before going ahead. */
  confirm: boolean;
  /** The new status, when the host sent one. */
  status: UpdateStatusView | null;
}

/**
 * Hand a verified update to the helper, from Settings or the pop-up.
 *
 * REM-SET-UPDATES — what the response establishes is that a detached helper was
 * started. The helper waits for this process to exit before it re-checks the
 * channel, verifies the bundle and replaces any files, so the message never
 * says the update is being installed.
 */
export async function applyHostUpdate(confirm: boolean): Promise<ApplyOutcome> {
  try {
    const result = await api.applyHostUpdate(confirm);
    // A deferral answers with the host's waiting work, not an update status.
    const status = "installation" in result ? result : null;
    if (result.ok && status !== null) {
      // In the desktop window, step aside so the updated version can open.
      quitDesktopForUpdate();
      return {
        message:
          `The verified update helper for ${"version" in result ? result.version ?? "this update" : "this update"} has started. Raiker will close, ` +
          "and the helper verifies the signed bundle before it replaces anything. " +
          "Nothing on this installation has changed yet.",
        confirm: false,
        status,
      };
    }
    if (result.reason_code === "waiting_work") {
      return { message: "An update would interrupt work in progress. Select Update again to confirm.", confirm: true, status };
    }
    return { message: result.message, confirm: false, status };
  } catch (error) {
    return {
      message: failure("The update handover was not confirmed", "The helper may already have started.", "Reopen Updates and check the installed version before restarting the update.", error),
      confirm: false,
      status: null,
    };
  }
}

/** What to do once the browser has the installer. */
export const AFTER_DOWNLOAD =
  "Your browser is downloading it. When it finishes, quit Raiker and open the file. Your data is kept.";
