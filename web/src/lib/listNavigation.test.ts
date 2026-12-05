import { describe, expect, it } from "vitest";
import { setToken } from "./api/core";
import { listNavigationEpoch, readChatsPosition, readProjectsPosition, saveChatsPosition, saveProjectsPosition } from "./listNavigation";

describe("list navigation ownership", () => {
  it("clears navigation at sign-out and rejects late cleanup from the old owner", () => {
    setToken("owner-a");
    const epoch = listNavigationEpoch();
    const position = { query: "private query", scope: "all" as const, project: "p1", archived: false, loaded: 70, selected: "s1", messageSearch: false, scroll: 420 };
    saveChatsPosition(position, epoch);
    expect(readChatsPosition()).toEqual(position);
    setToken(null);
    saveChatsPosition(position, epoch);
    expect(readChatsPosition()).toBeNull();
  });

  it("remembers project position independently from chats", () => {
    const position = { scope: "archived" as const, shown: 40, selected: "p1", section: "evidence", scroll: 510 };
    saveProjectsPosition(position, listNavigationEpoch());
    expect(readProjectsPosition()).toEqual(position);
    expect(readChatsPosition()).toBeNull();
  });
});
