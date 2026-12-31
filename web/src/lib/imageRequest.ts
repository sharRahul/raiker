/**
 * What an image prompt asks for besides the picture: its shape, and how many.
 *
 * The provider takes both as settings, so Raiker sends them as settings, but the
 * owner says them in the prompt ("a wide poster, three versions") instead of
 * choosing them from a control. Only wording about the picture itself counts:
 * "a wide river" and "three cats" are subjects, and stay one square image.
 */
export interface ImageRequest {
  shape: "square" | "landscape" | "portrait" | null;
  /** 1 when the prompt names no number. Never above `most`. */
  count: number;
  /** The prompt without the words that asked for several, so that each picture
   * is not drawn as a sheet of them. */
  prompt: string;
}

const PICTURE = "(?:image|picture|photo|photograph|poster|banner|illustration|painting|drawing|graphic|wallpaper|cover|canvas|logo|mockup|format|orientation|layout|version|crop|aspect)s?";
/** A shape word, then at most two words, then a word for the picture. */
const said = (words: string) => new RegExp(`\\b(?:${words})(?:[\\s-]+[\\w']+){0,2}?[\\s-]+${PICTURE}\\b`, "i");
const LANDSCAPE = [said("wide|widescreen|wide-screen|horizontal|landscape"), /\b(?:16:9|16:10|3:2|4:3|21:9)\b/];
const PORTRAIT = [said("tall|vertical|portrait"), /\b(?:9:16|10:16|2:3|3:4|4:5)\b/, /\bphone (?:wallpaper|background)\b/i];
const SQUARE = [said("square"), /\b1:1\b/];

const NUMBERS: Record<string, number> = {
  two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10, "a couple of": 2, "a few": 3, several: 4,
};
const NUMBER = `(\\d{1,2}|${Object.keys(NUMBERS).join("|")})\\s+(?:different\\s+|separate\\s+|alternative\\s+)?`;
/** "Images" and "pictures" count only as "three images of …": on their own they
 * may be in the scene ("a wall with three pictures"). */
const SEVERAL = new RegExp(
  `\\b${NUMBER}(?:(?:versions|variations|variants|options|alternatives|takes)\\b(?:\\s+(?:of|for)\\b)?|(?:images|pictures)\\s+of\\b)`,
  "i",
);

export function readImageRequest(text: string, most: number): ImageRequest {
  const any = (patterns: RegExp[]) => patterns.some((pattern) => pattern.test(text));
  const shape = any(LANDSCAPE) ? "landscape" : any(PORTRAIT) ? "portrait" : any(SQUARE) ? "square" : null;
  const match = SEVERAL.exec(text);
  const asked = match === null ? 1 : (NUMBERS[match[1].toLowerCase()] ?? Number(match[1]));
  const count = Math.max(1, Math.min(most, asked));
  let prompt = text.trim();
  if (match !== null && asked > 1) {
    const rest = `${text.slice(0, match.index)} ${text.slice(match.index + match[0].length)}`
      .replace(/\s+/g, " ")
      .replace(/\s+([,.;!?])/g, "$1")
      .replace(/(?:[,;]|\b(?:and|in|as|with|make|give me|show me))[\s.]*$/i, "")
      .replace(/^[\s,.;:]+/, "")
      .trim();
    // A prompt that says nothing else is sent as it is.
    if (/[\p{L}]{3}/u.test(rest)) prompt = rest;
  }
  return { shape, count, prompt };
}

/** The offered size of that shape, or the one already in use. */
export function sizeForShape(shape: ImageRequest["shape"], sizes: readonly string[], otherwise: string): string {
  if (shape === null) return otherwise;
  return sizes.find((size) => {
    const [width, height] = size.split("x").map(Number);
    return shape === "square" ? width === height : shape === "landscape" ? width > height : width < height;
  }) ?? otherwise;
}
