/** The first file a request names, such as `README.md` or `@src/app.py`, or null. */
const FILE = /(?:^|[\s`"'(@])((?:[\w.-]+\/)*[\w-][\w.-]*\.[A-Za-z][A-Za-z0-9]{0,7})(?=$|[\s`"'),:;!?]|\.(?:\s|$))/;

export function mentionedFile(text: string): string | null {
  // A link is an address, not a file here.
  return FILE.exec(text.replace(/\bhttps?:\/\/\S+/g, " "))?.[1] ?? null;
}
