#!/usr/bin/env python3
"""Draw the Jarvis arc-reactor icon. Re-run to regenerate the committed PNGs."""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "Jarvis" / "Assets.xcassets"


def reactor(size: int) -> np.ndarray:
    y, x = np.mgrid[0:size, 0:size]
    cx = (size - 1) / 2
    dx = (x - cx) / cx
    dy = (y - cx) / cx
    radius = np.sqrt(dx * dx + dy * dy)
    angle = np.arctan2(dy, dx)

    image = np.zeros((size, size, 3), dtype=np.float32)
    image[..., 0] = 0.015
    image[..., 1] = 0.02
    image[..., 2] = 0.035

    vignette = np.clip(1 - radius * 0.55, 0, 1)
    image *= vignette[..., None]

    def ring(center: float, width: float, color: tuple[float, float, float], alpha: float) -> None:
        band = np.exp(-((radius - center) ** 2) / (2 * width * width))
        for channel, value in enumerate(color):
            image[..., channel] += band * value * alpha

    ring(0.78, 0.012, (0.30, 0.88, 1.0), 0.85)
    ring(0.66, 0.008, (0.90, 0.72, 0.38), 0.7)
    ring(0.52, 0.02, (0.25, 0.75, 0.95), 0.35)

    spokes = (np.cos(angle * 8) > 0.92) & (radius > 0.42) & (radius < 0.74)
    image[spokes, 0] += 0.15
    image[spokes, 1] += 0.55
    image[spokes, 2] += 0.7

    core = np.exp(-(radius**2) / (2 * 0.18 * 0.18))
    image[..., 0] += core * 0.35
    image[..., 1] += core * 0.85
    image[..., 2] += core * 1.0

    hot = np.exp(-(radius**2) / (2 * 0.06 * 0.06))
    image += hot[..., None] * 0.85

    return np.clip(image, 0, 1)


def write_png(path: Path, pixels: np.ndarray) -> None:
    height, width, _ = pixels.shape
    rgb = (pixels * 255).astype(np.uint8)
    raw = b"".join(b"\x00" + rgb[row].tobytes() for row in range(height))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)


def main() -> None:
    icon = reactor(1024)
    write_png(ASSETS / "AppIcon.appiconset" / "AppIcon.png", icon)
    for filename, size in (("LaunchMark.png", 200), ("LaunchMark@2x.png", 400), ("LaunchMark@3x.png", 600)):
        write_png(ASSETS / "LaunchMark.imageset" / filename, reactor(size))
    print("wrote reactor icons")


if __name__ == "__main__":
    main()
