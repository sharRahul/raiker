import { render, screen } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import BuildFileTarget from "./BuildFileTarget.svelte";
import { mentionedFile } from "../fileMention";
import { stubFetch } from "../test-helpers";

afterEach(() => vi.unstubAllGlobals());

describe("BuildFileTarget", () => {
  it("shows the resolved file and warns about its namesake", async () => {
    stubFetch({
      "GET /api/build/file-target": {
        requested: "README.md", path: "app/README.md", exists: true, repository: "app",
        others: [{ where: "project", path: "/projects/notes/README.md" }],
      },
    });
    render(BuildFileTarget, { draft: "Read README.md", folder: "app", project: "Notes" });
    expect(await screen.findByText("app/README.md")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("/projects/notes/README.md");
    expect(screen.getByText("Conversation in Notes")).toBeInTheDocument();
  });

  it("finds the file a request names, and not a web address", () => {
    expect(mentionedFile("Read README.md from the repo.")).toBe("README.md");
    expect(mentionedFile("fix `src/lib/app.ts`, please")).toBe("src/lib/app.ts");
    expect(mentionedFile("see https://example.com/a.html")).toBeNull();
    expect(mentionedFile("Add a login page e.g. now")).not.toBe("page");
    expect(mentionedFile("bump to 1.2")).toBeNull();
  });
});
