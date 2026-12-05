/** Transient list position within one signed-in browser session. Never stored on disk. */
export interface ChatsListPosition {
  query: string;
  scope: "all" | "chat" | "routine";
  project: string;
  archived: boolean;
  loaded: number;
  selected: string | null;
  messageSearch: boolean;
  scroll: number;
}
export interface ProjectsListPosition {
  scope: "active" | "archived";
  shown: number;
  selected: string | null;
  section: string;
  scroll: number;
}
let epoch = 0;
let chats: ChatsListPosition | null = null;
let projects: ProjectsListPosition | null = null;
export const listNavigationEpoch = () => epoch;
export const readChatsPosition = () => chats && { ...chats };
export const readProjectsPosition = () => projects && { ...projects };
export function saveChatsPosition(position: ChatsListPosition, ownerEpoch: number): void {
  if (ownerEpoch === epoch) chats = position;
}
export function saveProjectsPosition(position: ProjectsListPosition, ownerEpoch: number): void {
  if (ownerEpoch === epoch) projects = position;
}
/** Invalidates still-mounted views too, so logout cleanup cannot repopulate old state. */
export function resetListNavigation(): void {
  epoch += 1;
  chats = projects = null;
}
