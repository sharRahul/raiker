// SPDX-License-Identifier: Apache-2.0
/**
 * What the "another computer" page can ask of the shell: connect, and hear how
 * it went. The shell checks the address again and ignores any other sender.
 *
 * A sandboxed preload cannot `require` sibling modules, so the channel names
 * repeat `remote.ts`; `test/remote.test.ts` fails if they drift.
 */
import { contextBridge, ipcRenderer, type IpcRendererEvent } from "electron";

contextBridge.exposeInMainWorld(
  "raikerRemote",
  Object.freeze({
    connect(target: string, port: string): void {
      ipcRenderer.send("raiker-remote:connect", String(target), String(port));
    },
    onState(listener: (state: unknown) => void): void {
      ipcRenderer.on("raiker-remote:state", (_event: IpcRendererEvent, state: unknown) => listener(state));
    },
  }),
);
