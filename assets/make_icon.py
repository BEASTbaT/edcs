# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
"""Makes every picture of the logo from branding/logo.png. Needs Pillow:

    python3 assets/make_icon.py

The logo's dark grey disappears on a dark background, so the app and GitHub's
dark theme get it in light grey, and the app icon sits on a dark tile, which
shows up on light and dark taskbars alike.
"""
import os

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORANGE = (255, 157, 0)
LIGHT = (222, 226, 233)
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)


def path(*parts: str) -> str:
    return os.path.join(ROOT, *parts)


def fit(img: Image.Image, width: int) -> Image.Image:
    return img.resize((width, round(width * img.height / img.width)), Image.LANCZOS)


def lightened(logo: Image.Image) -> Image.Image:
    """The logo with its grey made light and the star left orange."""
    star = logo.getchannel("R").point(lambda v: 255 if v > 170 else 0)
    img = Image.new("RGB", logo.size, LIGHT)
    img.paste(ORANGE, mask=star)
    img.putalpha(logo.getchannel("A"))
    return img


def icon(light: Image.Image, size: int) -> Image.Image:
    """The app icon. The logo fills more of the tile at small sizes."""
    s = 1024
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ImageDraw.Draw(img).rounded_rectangle((16, 16, s - 16, s - 16), radius=210,
                                          fill=(14, 16, 20, 255),
                                          outline=(43, 48, 59, 255), width=12)
    mark = fit(light, int(s * (0.96 if size <= 48 else 0.86)))
    img.alpha_composite(mark, ((s - mark.width) // 2, (s - mark.height) // 2))
    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    logo = Image.open(path("branding", "logo.png")).convert("RGBA")
    light = lightened(logo)
    icons = [icon(light, n) for n in ICO_SIZES]
    icons[-1].save(path("assets", "edcs.png"), optimize=True)
    icons[-1].save(path("assets", "edcs.ico"), sizes=[(n, n) for n in ICO_SIZES],
                   append_images=icons[:-1])
    fit(light, 54).save(path("assets", "logo_small.png"), optimize=True)    # the header
    fit(light, 132).save(path("assets", "logo.png"), optimize=True)         # About
    fit(logo, 640).save(path("docs", "logo.png"), optimize=True)            # the README
    fit(light, 640).save(path("docs", "logo-dark.png"), optimize=True)
    cup = Image.open(path("branding", "kofi_symbol.png")).convert("RGBA")
    cup = fit(cup, 25)
    gap = Image.new("RGBA", (cup.width + 5, cup.height), (0, 0, 0, 0))      # before the text
    gap.paste(cup)
    gap.save(path("assets", "kofi.png"), optimize=True)                     # About


if __name__ == "__main__":
    main()
