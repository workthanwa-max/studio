"""Visual Director Contact Sheet generator: tiles shot keyframes into one labeled inspection grid."""

from __future__ import annotations

import math
from pathlib import Path
from PIL import Image, ImageDraw


def generate_contact_sheet(
    labeled_frames: list[tuple[str, Path]],
    output_path: Path,
    cols: int = 3,
    tile_w: int = 480,
    tile_h: int = 270,
    pad: int = 12,
    header_h: int = 28,
) -> Path:
    """Create a labeled contact sheet PNG from a list of (label, png_path) pairs."""
    valid = [(label, path) for label, path in labeled_frames if path.is_file()]
    if not valid:
        raise ValueError("No valid PNG frames provided for contact sheet")
    cols = max(1, min(cols, len(valid)))
    rows = math.ceil(len(valid) / cols)
    sheet_w = pad + cols * (tile_w + pad)
    sheet_h = pad + rows * (tile_h + header_h + pad)

    canvas = Image.new("RGB", (sheet_w, sheet_h), (18, 22, 30))
    draw = ImageDraw.Draw(canvas)

    for idx, (label, path) in enumerate(valid):
        r, c = divmod(idx, cols)
        x = pad + c * (tile_w + pad)
        y = pad + r * (tile_h + header_h + pad)
        draw.rectangle([x, y, x + tile_w, y + header_h], fill=(30, 38, 52))
        draw.text((x + 10, y + 7), label, fill=(235, 240, 248))
        with Image.open(path) as img:
            tile = img.convert("RGB").resize((tile_w, tile_h), Image.Resampling.LANCZOS)
            canvas.paste(tile, (x, y + header_h))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output_path)
    return output_path
