#!/usr/bin/env python3
"""Rebuild Tbrowser's vector source, PNG preview and macOS icon (requires Pillow)."""
from pathlib import Path

from PIL import Image, ImageDraw

ASSETS = Path(__file__).resolve().parents[1] / "assets"
SVG = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024">
  <title>Tbrowser</title>
  <desc>A white T inside a green browser globe on a soft white macOS tile.</desc>
  <rect x="32" y="32" width="960" height="960" rx="224" fill="#F7F9F7"/>
  <rect x="60" y="60" width="904" height="904" rx="202" fill="none" stroke="#E2E9E5" stroke-width="12"/>
  <circle cx="512" cy="512" r="326" fill="#087A5B"/>
  <ellipse cx="512" cy="512" rx="180" ry="296" fill="none" stroke="#50CDA9" stroke-width="20"/>
  <ellipse cx="512" cy="512" rx="296" ry="116" fill="none" stroke="#59C3D4" stroke-width="20"/>
  <path d="M350 352 H674 V430 H555 V704 H469 V430 H350 Z" fill="#FFFFFF"/>
</svg>
'''


def main():
    # Supersampling preserves the authored vector geometry at every Dock size.
    scale = 4
    image = Image.new("RGBA", (1024 * scale, 1024 * scale))
    draw = ImageDraw.Draw(image)

    def box(values):
        return tuple(int(v * scale) for v in values)

    draw.rounded_rectangle(box((32, 32, 992, 992)), 224 * scale, fill="#F7F9F7")
    draw.rounded_rectangle(box((54, 54, 970, 970)), 208 * scale,
                           outline="#E2E9E5", width=12 * scale)
    draw.ellipse(box((186, 186, 838, 838)), fill="#087A5B")
    draw.ellipse(box((322, 206, 702, 818)), outline="#50CDA9", width=20 * scale)
    draw.ellipse(box((206, 386, 818, 638)), outline="#59C3D4", width=20 * scale)
    draw.polygon([(x * scale, y * scale) for x, y in
                  [(350, 352), (674, 352), (674, 430), (555, 430),
                   (555, 704), (469, 704), (469, 430), (350, 430)]], fill="white")
    image = image.resize((1024, 1024), Image.Resampling.LANCZOS)
    (ASSETS / "Tbrowser.svg").write_text(SVG)
    image.save(ASSETS / "Tbrowser.png")
    image.save(ASSETS / "Tbrowser.icns", sizes=[(16, 16), (32, 32), (64, 64),
                                              (128, 128), (256, 256), (512, 512),
                                              (1024, 1024)])


if __name__ == "__main__":
    main()
