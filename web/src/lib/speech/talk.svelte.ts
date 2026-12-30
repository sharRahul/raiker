/**
 * Talk to Raiker from the composer's microphone.
 *
 * Talking needs an installed ear and an installed voice; dictation needs only
 * the first. The conversation itself is Chat's (`ConversationPanel`), so Home
 * asks for one here and opens Chat, which takes the request once it can start.
 */
import type { VoiceStatus } from "../generated/apiContract";

const installed = (state: string) => state === "installed" || state === "ready" || state === "paused";

export function canTalk(view: VoiceStatus): boolean {
  return installed(view.listening.state) && installed(view.speaking.state);
}

let wanted = $state(false);

export const talkRequest = {
  get wanted() {
    return wanted;
  },
  ask() {
    wanted = true;
  },
  take() {
    wanted = false;
  },
};
