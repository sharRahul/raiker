import { expect, it, vi } from "vitest";
import { githubManifestForm, isGithubNewAppPage, postGithubAppManifest } from "./githubAppLink";

const MANIFEST = JSON.stringify({ url: "https://github.com/sharRahul/Raiker", default_permissions: { contents: "write" } });

it("posts the manifest to GitHub's own new-App page, as the App Manifest flow requires", () => {
  const form = githubManifestForm(document, "https://github.com/settings/apps/new?state=abc", MANIFEST);
  expect(form.method).toBe("post");
  expect(form.action).toBe("https://github.com/settings/apps/new?state=abc");
  const field = form.querySelector<HTMLInputElement>("input[name=manifest]");
  expect(field?.value).toBe(MANIFEST);
  expect(form.elements).toHaveLength(1);
});

it("accepts an organisation's page and nothing that is not GitHub's", () => {
  expect(isGithubNewAppPage("https://github.com/organizations/acme-co/settings/apps/new?state=s")).toBe(true);
  for (const bad of [
    "http://github.com/settings/apps/new",
    "https://evil.test/settings/apps/new",
    "https://github.com.evil.test/settings/apps/new",
    "https://github.com/settings/apps/new/../../login",
    "https://github.com/login/oauth/authorize",
    "not a url",
  ]) {
    expect(isGithubNewAppPage(bad)).toBe(false);
    expect(() => githubManifestForm(document, bad, MANIFEST)).toThrow("github_app_manifest_target_invalid");
  }
});

it("submits the form in this tab", () => {
  const submit = vi.spyOn(HTMLFormElement.prototype, "submit").mockImplementation(() => {});
  postGithubAppManifest("https://github.com/settings/apps/new?state=abc", MANIFEST);
  expect(submit).toHaveBeenCalledOnce();
  expect(document.body.querySelector("form[action='https://github.com/settings/apps/new?state=abc']")).not.toBeNull();
  submit.mockRestore();
});
