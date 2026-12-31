# SPDX-License-Identifier: Apache-2.0
"""Build web and desktop icons from the two Raiker Raven masters.

Install Pillow and run python scripts/render_brand_icons.py, followed by
python scripts/desktop_installer_art.py for the installer artwork.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "web" / "public"
MASTER = ROOT / "docs" / "brand" / "raiker-raven.png"


def tile(master: Image.Image, size: int) -> Image.Image:
    """Round the tile before downsampling to preserve smooth transparent corners."""
    mask = Image.new("L", master.size)
    edge = master.width - 1
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, edge, edge), radius=master.width * 0.225, fill=255)
    image = master.copy()
    image.putalpha(mask)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def main() -> None:
    with Image.open(MASTER) as source:
        if source.width != source.height or source.width < 1024:
            raise ValueError("Use a square raven master at least 1024 pixels wide")
        master = source.convert("RGB")

    assets = ROOT / "raiker" / "assets"
    app = tile(master, 512)
    app.save(assets / "raiker-icon.png")
    app.save(assets / "raiker-icon.ico", sizes=[(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
    tile(master, 1024).save(assets / "raiker-icon.icns")
    app.save(PUBLIC / "icon-512.png")
    tile(master, 192).save(PUBLIC / "icon-192.png")
    # Apple applies its own corner mask. Android can crop to a circle with
    # a safe radius of 40%, so inset the wing and tail on a matching navy field.
    master.resize((180, 180), Image.Resampling.LANCZOS).save(PUBLIC / "apple-touch-icon.png")
    safe = Image.new("RGB", (512, 512), master.crop((20, 20, 120, 120)).resize((1, 1)).getpixel((0, 0)))
    safe.paste(master.resize((360, 360), Image.Resampling.LANCZOS), (76, 76))
    safe.save(PUBLIC / "icon-maskable-512.png")

    # Fixed installer and home-screen assets retain the original navy tile.
    with Image.open(MASTER.with_name("raiker-raven-light.png")) as source:
        if source.size != master.size:
            raise ValueError("Raven masters must have matching dimensions")
        light = source.convert("RGB")
    tile(light, 512).save(ROOT / "desktop" / "static" / "raiker-icon-light.png")
    for suffix, artwork in (("", light), ("-dark", master)):
        for size in (16, 32):
            tile(artwork, size).save(PUBLIC / f"favicon{suffix}-{size}x{size}.png")
        tile(artwork, 384).save(PUBLIC / f"raiker-mark{suffix}.png")
        tile(artwork, 192).save(ROOT / "desktop" / "static" / f"raiker-mark{suffix}.png")
    app.save(PUBLIC / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])


if __name__ == "__main__":
    main()
