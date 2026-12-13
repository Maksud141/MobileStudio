#!/usr/bin/env python3
"""Regenerate MobileStudio launcher/notification icon PNGs.

The icon PNGs are binary, so they cannot travel through every code-review /
snapshot channel. This script redraws them deterministically (same design as
the approved preview: navy gradient, white phone outline, teal "M", amber
"</>") and is run in CI before the Gradle build. It is also safe to run
locally:  python3 scripts/generate_mobilestudio_icons.py
Requires Pillow.
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "resources" / "src" / "main" / "res"

TOP = (15, 24, 64)       # navy
BOTTOM = (10, 59, 89)    # deep teal-navy
WHITE = (255, 255, 255)
TEAL = (45, 212, 191)
AMBER = (245, 176, 0)

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def font(size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def draw_master(size: int = 1024) -> Image.Image:
    """Draw the square icon at `size` px (supersampled by caller)."""
    img = Image.new("RGB", (size, size), TOP)
    px = img.load()
    for y in range(size):
        t = y / max(size - 1, 1)
        row = tuple(round(TOP[i] + (BOTTOM[i] - TOP[i]) * t) for i in range(3))
        for x in range(size):
            px[x, y] = row
    d = ImageDraw.Draw(img)
    s = size / 1024.0

    # Phone outline
    box = [300 * s, 140 * s, 724 * s, 884 * s]
    d.rounded_rectangle(box, radius=64 * s, outline=WHITE, width=max(2, round(34 * s)))
    # Speaker + home bar
    d.rounded_rectangle([452 * s, 196 * s, 572 * s, 228 * s], radius=16 * s, fill=WHITE)
    d.rounded_rectangle([452 * s, 796 * s, 572 * s, 828 * s], radius=16 * s, fill=WHITE)
    # "M"
    d.text((512 * s, 500 * s), "M", font=font(round(330 * s)), fill=TEAL, anchor="mm")
    # "</>"
    d.text((512 * s, 706 * s), "</>", font=font(round(120 * s)), fill=AMBER, anchor="mm")
    return img


def save(img: Image.Image, path: Path, mode: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img.convert(mode).save(path, "PNG")
    print("wrote", path.relative_to(ROOT), img.size)


def main() -> None:
    master = draw_master(1024)
    round_mask = Image.new("L", (1024, 1024), 0)
    ImageDraw.Draw(round_mask).ellipse([0, 0, 1024, 1024], fill=255)
    rounded = master.convert("RGBA")
    rounded.putalpha(round_mask)

    densities = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}
    for density, px in densities.items():
        folder = RES / f"mipmap-{density}"
        square = master.resize((px, px), Image.LANCZOS)
        circ = rounded.resize((px, px), Image.LANCZOS)
        save(square, folder / "ic_launcher.png", "RGB")
        save(square, folder / "ic_launcher_cogo.png", "RGB")
        save(square, folder / "ic_launcher_foreground.png", "RGBA")
        save(circ, folder / "ic_launcher_round.png", "RGBA")
        save(circ, folder / "ic_launcher_cogo_round.png", "RGBA")

    notif = {"mdpi": 24, "hdpi": 36, "xhdpi": 48, "xxhdpi": 72, "xxxhdpi": 96}
    for density, px in notif.items():
        save(
            master.resize((px, px), Image.LANCZOS),
            RES / f"drawable-{density}" / "ic_launcher_notification.png",
            "RGBA",
        )

    save(master.resize((512, 512), Image.LANCZOS),
         ROOT / "app" / "src" / "main" / "ic_launcher-playstore.png", "RGB")


if __name__ == "__main__":
    main()
