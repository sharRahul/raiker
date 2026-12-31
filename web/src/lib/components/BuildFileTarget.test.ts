import { render, screen, waitFor } from "@testing-library/svelte";
import { afterEach, describe, expect, it, vi } from "vitest";
import BuildFileTarget from "./BuildFileTarget.svelte";
import { mentionedFile } from "../fileMention";
import { stubFetch } from "../test-helpers";

afterEach(() => vi.unstubAllGlobals());

describe("BuildFileTarget", () => {
  it("warns about a file with the same name, and says which one the turn means", async () => {
    stubFetch({
      "GET /api/build/file-target": {
        requested: "README.md", path: "app/README.md", exists: true, repository: "app",
        others: [{ where: "project", path: "/projects/notes/README.md" }],
      },
    });
    render(BuildFileTarget, { draft: "Read README.md", folder: "app" });
    expect(await screen.findByText("app/README.md")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("/projects/notes/README.md");
    expect(screen.getByRole("status")).toHaveTextContent("Edits go to app.");
  });

  it("shows nothing when the name is not ambiguous", async () => {
    const asked = stubFetch({
      "GET /api/build/file-target": { requested: "README.md", path: "app/README.md", exists: true, repository: "app", others: [] },
    });
    render(BuildFileTarget, { draft: "Read README.md", folder: "app" });
    await waitFor(() => expect(asked).toHaveBeenCalled());
    expect(screen.queryByTestId("build-file-target")).toBeNull();
  });

  it("finds the file a request names, and not a web address", () => {
    expect(mentionedFile("Read README.md from the repo.")).toBe("README.md");
    expect(mentionedFile("fix `src/lib/app.ts`, please")).toBe("src/lib/app.ts");
    expect(mentionedFile("see https://example.com/a.html")).toBeNull();
    expect(mentionedFile("Add a login page e.g. now")).not.toBe("page");
    expect(mentionedFile("bump to 1.2")).toBeNull();
  });
});
