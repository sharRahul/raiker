# SPDX-License-Identifier: Apache-2.0
"""Build web and desktop icons from the two Raiker Raven masters.

Install Pillow and resvg-py and run python scripts/render_brand_icons.py, followed by
python scripts/desktop_installer_art.py for the installer artwork.
"""

from __future__ import annotations

import struct
from io import BytesIO
from pathlib import Path

import resvg_py
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "web" / "public"
MASTER = ROOT / "docs" / "brand" / "raiker-raven.svg"


def tile(master: Image.Image, size: int) -> Image.Image:
    """Round the tile before downsampling to preserve smooth transparent corners."""
    mask = Image.new("L", master.size)
    edge = master.width - 1
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, edge, edge), radius=master.width * 0.225, fill=255)
    image = master.copy()
    image.putalpha(mask)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def render(path: Path) -> Image.Image:
    preview = path.with_suffix(".png")
    preview.write_bytes(resvg_py.svg_to_bytes(svg_path=str(path)))
    with Image.open(preview) as source:
        return source.convert("RGBA")


def surface(mark: Image.Image, color: str) -> Image.Image:
    canvas = Image.new("RGB", mark.size, color)
    canvas.paste(mark, mask=mark)
    return canvas


def mac_icons(mark: Image.Image, output: Path, icns: Path | None = None) -> None:
    # The macOS rounded square occupies 824 of 1024 pixels. Keep the live Dock
    # replacement on exactly the same grid as Finder's packaged icon.
    canvas = Image.new("RGBA", (1024, 1024))
    canvas.alpha_composite(tile(mark, 824), (100, 100))
    canvas.save(output)
    if icns is None:
        return
    # Explicit PNG chunks include the two small 1x slots Pillow omits.
    chunks = bytearray()
    slots = {
        b"icp4": 16, b"icp5": 32, b"ic07": 128, b"ic08": 256, b"ic09": 512,
        b"ic11": 32, b"ic12": 64, b"ic13": 256, b"ic14": 512, b"ic10": 1024,
    }
    for tag, size in slots.items():
        data = BytesIO()
        canvas.resize((size, size), Image.Resampling.LANCZOS).save(data, "PNG")
        chunks.extend(struct.pack(">4sI", tag, 8 + data.tell()))
        chunks.extend(data.getvalue())
    icns.write_bytes(struct.pack(">4sI", b"icns", 8 + len(chunks)) + chunks)


def desktop_icons(master: Image.Image, paper: Image.Image, assets: Path, static: Path) -> None:
    mac_icons(master, static / "dock-dark.png", assets / "raiker-icon.icns")
    mac_icons(paper, static / "dock-light.png")
    template = MASTER.with_name("raiker-menu.svg")
    for suffix, size in (("", 18), ("@2x", 36)):
        (static / f"RavenTemplate{suffix}.png").write_bytes(
            resvg_py.svg_to_bytes(svg_path=str(template), width=size, height=size)
        )

    # Widen the wing and tail and omit the subpixel eye below 32px.
    with Image.open(BytesIO(resvg_py.svg_to_bytes(svg_path=str(MASTER.with_name("raiker-small.svg"))))) as mark:
        compact = surface(mark, "#101216")
    sizes = (16, 20, 24, 32, 40, 48, 64, 128, 256)
    frames = [tile(compact if size < 32 else master, size) for size in sizes]
    frames[-1].save(
        assets / "raiker-icon.ico", sizes=[frame.size for frame in frames], append_images=frames[:-1]
    )
    linux = static.parent / "build-resources" / "linux-icons"
    linux.mkdir(exist_ok=True)
    for size in (16, 22, 24, 32, 48, 64, 96, 128, 256, 512):
        tile(compact if size < 32 else master, size).save(linux / f"{size}x{size}.png")


def main() -> None:
    dark = render(MASTER)
    light = render(MASTER.with_name("raiker-raven-light.svg"))
    master = surface(dark, "#101216")
    assets = ROOT / "raiker" / "assets"
    app = tile(master, 512)
    app.save(assets / "raiker-icon.png")
    app.save(PUBLIC / "icon-512.png")
    tile(master, 192).save(PUBLIC / "icon-192.png")
    # Apple applies its own corner mask. Android can crop to a circle with
    # a safe radius of 40%, so inset the wing and tail on a matching dark field.
    master.resize((180, 180), Image.Resampling.LANCZOS).save(PUBLIC / "apple-touch-icon.png")
    safe = Image.new("RGB", (512, 512), "#101216")
    inset = dark.resize((360, 360), Image.Resampling.LANCZOS)
    safe.paste(inset, (76, 76), inset)
    safe.save(PUBLIC / "icon-maskable-512.png")

    # Launchers sit on arbitrary wallpapers. Embedded marks inherit the host surface.
    static = ROOT / "desktop" / "static"
    paper = surface(light, "#F7F6F2")
    desktop_icons(master, paper, assets, static)
    tile(paper, 512).save(static / "raiker-icon-light.png")
    for suffix, artwork, backdrop in (("", light, paper), ("-dark", dark, master)):
        for size in (16, 32):
            tile(backdrop, size).save(PUBLIC / f"favicon{suffix}-{size}x{size}.png")
        for folder, size in ((PUBLIC, 384), (static, 192)):
            artwork.resize((size, size), Image.Resampling.LANCZOS).save(
                folder / f"raiker-mark{suffix}.png"
            )
    app.save(PUBLIC / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])


if __name__ == "__main__":
    main()
