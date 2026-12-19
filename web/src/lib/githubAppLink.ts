/**
 * Registering the owner's own GitHub App with GitHub's App Manifest flow
 * ("Registering a GitHub App from a manifest").
 *
 * The server builds the manifest and the `state` that binds GitHub's answer to
 * this owner and this session (`POST /api/github/app/manifest`). GitHub's flow
 * starts with a form `POST` of that manifest to `github.com/settings/apps/new`,
 * which a link cannot make, so this builds the form and submits it. The owner
 * names the App and clicks Create; GitHub sends the browser back to Raiker with
 * a one-time code, which the server exchanges for the App. Nothing is
 * registered until the owner clicks Create on GitHub's own page.
 */

const GITHUB_NEW_APP_PATHS = /^\/(?:settings\/apps\/new|organizations\/[A-Za-z0-9-]{1,39}\/settings\/apps\/new)$/;

/** Only GitHub's own new-App page may receive the manifest. */
export function isGithubNewAppPage(actionUrl: string): boolean {
  try {
    const url = new URL(actionUrl);
    return url.protocol === "https:" && url.host === "github.com" && GITHUB_NEW_APP_PATHS.test(url.pathname);
  } catch {
    return false;
  }
}

export function githubManifestForm(doc: Document, actionUrl: string, manifest: string): HTMLFormElement {
  if (!isGithubNewAppPage(actionUrl)) throw new Error("github_app_manifest_target_invalid");
  const form = doc.createElement("form");
  form.method = "post";
  form.action = actionUrl;
  form.hidden = true;
  const field = doc.createElement("input");
  field.type = "hidden";
  field.name = "manifest";
  field.value = manifest;
  form.appendChild(field);
  return form;
}

/** Submit the manifest to GitHub in this tab; GitHub returns the browser to Raiker. */
export function postGithubAppManifest(actionUrl: string, manifest: string, doc: Document = document): void {
  const form = githubManifestForm(doc, actionUrl, manifest);
  doc.body.appendChild(form);
  form.submit();
}
