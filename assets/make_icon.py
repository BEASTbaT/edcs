# EDCS - Elite Dangerous Colonization Scout. Copyright (C) 2026 BEASTbaT
# SPDX-License-Identifier: GPL-3.0-or-later (see LICENSE and NOTICE)
import sys
from PIL import Image, ImageDraw
out = sys.argv[1]
S = 1024
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((32, 32, S - 32, S - 32), radius=200, fill=(14, 16, 20, 255),
                    outline=(43, 48, 59, 255), width=12)
orange = (255, 138, 31, 255)
blue = (79, 179, 255, 255)
green = (76, 195, 138, 255)
# bridge chain: start (blue) -> two bridges (green) -> target (orange ring)
pts = [(250, 780), (390, 640), (520, 510)]
tx, ty = 700, 330
chain = pts + [(tx, ty)]
for (x0, y0), (x1, y1) in zip(chain, chain[1:]):
    d.line((x0, y0, x1, y1), fill=(92, 99, 112, 255), width=26)
for i, (x, y) in enumerate(pts):
    r = 52 if i else 58
    d.ellipse((x - r, y - r, x + r, y + r), fill=blue if i == 0 else green)
for r, w in ((165, 32), (102, 28)):
    d.ellipse((tx - r, ty - r, tx + r, ty + r), outline=orange, width=w)
d.ellipse((tx - 46, ty - 46, tx + 46, ty + 46), fill=orange)
img = img.resize((256, 256), Image.LANCZOS)
img.save(f"{out}/edcs.png")
img.save(f"{out}/edcs.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
