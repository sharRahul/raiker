/**
 * A photo, made small enough to read quickly.
 *
 * A phone's camera writes about 4000 by 3000 pixels. A model is charged for the
 * pixels, so a small one on the owner's computer spent over a minute on a single
 * photo. Only JPEG, which is what cameras write: a screenshot's small text has to
 * stay readable, and a GIF or WebP may move. Nothing is lost by failing here:
 * whatever cannot be made smaller is sent as it was.
 */

/** Long enough for the print on a photographed page; a quarter of a phone photo's pixels. */
export const PHOTO_LONG_EDGE = 2048;
const PHOTO_QUALITY = 0.85;

export async function shrinkPhoto(file: File): Promise<File> {
  if (file.type !== "image/jpeg" || typeof createImageBitmap !== "function") return file;
  let image: ImageBitmap | null = null;
  try {
    // Turned the way the camera was held, so the copy needs no rotation note.
    image = await createImageBitmap(file, { imageOrientation: "from-image" });
    const scale = PHOTO_LONG_EDGE / Math.max(image.width, image.height);
    if (scale >= 1) return file;
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(image.width * scale);
    canvas.height = Math.round(image.height * scale);
    const context = canvas.getContext("2d");
    if (context === null) return file;
    context.imageSmoothingQuality = "high";
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, file.type, PHOTO_QUALITY));
    return blob !== null && blob.size < file.size ? new File([blob], file.name, { type: file.type }) : file;
  } catch {
    return file;
  } finally {
    image?.close();
  }
}
