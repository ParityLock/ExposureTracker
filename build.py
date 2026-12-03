"""Build standalone ExposureTracer.exe using PyInstaller and generate brand assets."""

from __future__ import annotations

import argparse
import math
import subprocess
import sys
from pathlib import Path


def generate_logo_assets(assets_dir: Path) -> tuple[Path, Path]:
    """Render a crisp 4x supersampled dark radar/graph logo PNG and multi-size .ico."""
    from PIL import Image, ImageDraw

    assets_dir.mkdir(parents=True, exist_ok=True)
    png_path = assets_dir / "logo.png"
    ico_path = assets_dir / "exposuretracer.ico"

    # Render at 1024x1024 and downsample with LANCZOS for clean anti-aliasing
    size = 1024
    cx, cy = size // 2, size // 2
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    base_draw = ImageDraw.Draw(img, "RGBA")

    # Rounded dark obsidian tile background
    pad = 48
    base_draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=210,
        fill=(10, 15, 26, 255),
        outline=(30, 41, 59, 255),
        width=18,
    )

    # Translucent radar overlay composited cleanly over background
    overlay = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ov_draw = ImageDraw.Draw(overlay, "RGBA")
    ov_draw.pieslice(
        [cx - 360, cy - 360, cx + 360, cy + 360],
        start=290,
        end=345,
        fill=(56, 189, 248, 42),
    )
    for r, alpha in ((360, 70), (255, 95), (150, 125)):
        ov_draw.ellipse(
            [cx - r, cy - r, cx + r, cy + r],
            outline=(56, 189, 248, alpha),
            width=7,
        )
    img = Image.alpha_composite(img, overlay)
    draw = ImageDraw.Draw(img, "RGBA")

    # Propagation graph nodes radiating from Patient Zero (center)
    satellites = [
        (-45, 255, 42, (255, 102, 0, 255)),     # HN orange
        (25, 290, 38, (255, 69, 0, 255)),       # Reddit red-orange
        (135, 245, 40, (56, 189, 248, 255)),    # Bluesky / Social cyan
        (210, 285, 36, (168, 85, 247, 255)),    # GitHub purple
        (275, 220, 32, (34, 197, 94, 255)),     # Dev.to green
    ]

    sat_coords: list[tuple[float, float, int, tuple[int, int, int, int]]] = []
    for deg, dist, nr, col in satellites:
        rad = math.radians(deg)
        nx = cx + math.cos(rad) * dist
        ny = cy + math.sin(rad) * dist
        sat_coords.append((nx, ny, nr, col))
        draw.line([(cx, cy), (nx, ny)], fill=(56, 189, 248, 175), width=14)

    # Secondary hop edge (repost chain)
    draw.line(
        [(sat_coords[0][0], sat_coords[0][1]), (sat_coords[1][0], sat_coords[1][1])],
        fill=(168, 85, 247, 170),
        width=10,
    )
    draw.line(
        [(sat_coords[2][0], sat_coords[2][1]), (sat_coords[3][0], sat_coords[3][1])],
        fill=(34, 197, 94, 160),
        width=10,
    )

    # Draw satellite nodes
    for nx, ny, nr, col in sat_coords:
        draw.ellipse(
            [nx - nr - 10, ny - nr - 10, nx + nr + 10, ny + nr + 10],
            fill=(10, 15, 26, 255),
        )
        draw.ellipse(
            [nx - nr, ny - nr, nx + nr, ny + nr],
            fill=col,
            outline=(226, 232, 240, 220),
            width=7,
        )

    # Central Patient Zero glowing node (amber/gold core)
    draw.ellipse(
        [cx - 104, cy - 104, cx + 104, cy + 104],
        outline=(245, 158, 11, 160),
        width=14,
    )
    draw.ellipse(
        [cx - 72, cy - 72, cx + 72, cy + 72],
        fill=(245, 158, 11, 255),
        outline=(255, 251, 235, 245),
        width=10,
    )

    logo_256 = img.resize((256, 256), Image.Resampling.LANCZOS)
    logo_256.save(png_path, format="PNG")
    logo_256.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    return png_path, ico_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Build ExposureTracer.exe with PyInstaller")
    parser.add_argument("--logo-only", action="store_true", help="Only generate assets/logo.png and .ico")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent
    assets = root / "assets"
    png_path, ico_path = generate_logo_assets(assets)
    print(f"Generated brand assets: {png_path} & {ico_path}")

    if args.logo_only:
        return 0

    sep = ";" if sys.platform.startswith("win") else ":"
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--noconsole",
        "--name", "ExposureTracer",
        "--icon", str(ico_path),
        "--add-data", f"{png_path}{sep}assets",
        "--hidden-import", "PyQt5.sip",
        "--exclude-module", "numpy",
        "--exclude-module", "matplotlib",
        "--exclude-module", "scipy",
        "--exclude-module", "pandas",
        "--exclude-module", "cv2",
        "--exclude-module", "torch",
        "--exclude-module", "PIL",
        "--exclude-module", "tkinter",
        "--exclude-module", "pytest",
        str(root / "main.py"),
    ]
    print("Running:", " ".join(cmd))
    res = subprocess.run(cmd, cwd=root)
    if res.returncode == 0:
        exe = root / "dist" / "ExposureTracer.exe"
        if exe.is_file():
            size_mb = exe.stat().st_size / (1024 * 1024)
            print(f"\nBuild successful: {exe} ({size_mb:.1f} MB)")
    return res.returncode


if __name__ == "__main__":
    raise SystemExit(main())
