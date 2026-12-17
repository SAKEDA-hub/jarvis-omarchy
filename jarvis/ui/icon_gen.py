"""Generates a crisp multi-resolution J.A.R.V.I.S. holographic arc-core icon (.ico & .png)."""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter


def generate_jarvis_icon(assets_dir: Path) -> tuple[Path, Path]:
    """Render a crisp Stark-HUD cyan arc core at 512px and export .png + multi-size .ico."""
    assets_dir.mkdir(parents=True, exist_ok=True)
    png_path = assets_dir / "jarvis_icon.png"
    ico_path = assets_dir / "jarvis.ico"

    size = 512
    cx = cy = size // 2
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))

    # 1. Dark obsidian circular backing
    bg = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d_bg = ImageDraw.Draw(bg)
    d_bg.ellipse([18, 18, size - 18, size - 18], fill=(4, 10, 18, 255), outline=(38, 198, 255, 190), width=4)

    # 2. Soft cyan glow layer
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d_glow = ImageDraw.Draw(glow)
    d_glow.ellipse([130, 130, size - 130, size - 130], fill=(32, 220, 255, 90))
    d_glow.ellipse([185, 185, size - 185, size - 185], fill=(120, 245, 255, 165))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=28))

    img = Image.alpha_composite(img, bg)
    img = Image.alpha_composite(img, glow)

    # 3. Precision geometric HUD arcs & ticks
    d = ImageDraw.Draw(img)

    # Outer segmented arcs
    outer_box = [48, 48, size - 48, size - 48]
    for start, end in ((15, 115), (140, 225), (255, 345)):
        d.arc(outer_box, start=start, end=end, fill=(56, 232, 255, 240), width=10)

    # Mid precision ring with fine notches
    mid_box = [96, 96, size - 96, size - 96]
    d.ellipse(mid_box, outline=(48, 190, 230, 120), width=3)
    for deg in range(0, 360, 15):
        rad = math.radians(deg)
        r1 = 152 if deg % 45 == 0 else 160
        r2 = 174
        x1 = cx + math.cos(rad) * r1
        y1 = cy + math.sin(rad) * r1
        x2 = cx + math.cos(rad) * r2
        y2 = cy + math.sin(rad) * r2
        color = (120, 245, 255, 240) if deg % 45 == 0 else (56, 210, 245, 150)
        d.line([(x1, y1), (x2, y2)], fill=color, width=5 if deg % 45 == 0 else 3)

    # Inner thick glowing reactor ring
    inner_box = [138, 138, size - 138, size - 138]
    for start, end in ((0, 75), (90, 165), (180, 255), (270, 345)):
        d.arc(inner_box, start=start, end=end, fill=(140, 248, 255, 255), width=14)

    # Inner hexagon core
    hex_r = 72
    pts = [
        (cx + math.cos(math.radians(a)) * hex_r, cy + math.sin(math.radians(a)) * hex_r)
        for a in range(30, 390, 60)
    ]
    d.polygon(pts, outline=(195, 252, 255, 255), fill=(26, 175, 225, 95))
    d.ellipse([cx - 26, cy - 26, cx + 26, cy + 26], fill=(220, 253, 255, 255))

    img.save(png_path, format="PNG")
    img.save(
        ico_path,
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )
    return ico_path, png_path
