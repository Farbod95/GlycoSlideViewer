"""Generate the application icon (glycoslide/resources/icon.png and packaging/glycoslide.ico)."""
import os

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def draw(size=1024):
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    s = size
    d.rounded_rectangle([s * 0.04, s * 0.04, s * 0.96, s * 0.96], radius=s * 0.2, fill=(28, 44, 74, 255))
    d.rounded_rectangle([s * 0.13, s * 0.13, s * 0.87, s * 0.87], radius=s * 0.06, fill=(244, 241, 246, 255))
    cols = [(201, 84, 160), (122, 66, 156), (150, 74, 50), (214, 120, 176)]
    n = 3
    pitch = s * 0.74 / n
    for r in range(n):
        for c in range(n):
            cx = s * 0.13 + pitch * (c + 0.5)
            cy = s * 0.13 + pitch * (r + 0.5)
            rad = pitch * 0.36
            if (r, c) == (1, 2):
                continue  # a "missing core"
            d.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=cols[(r * n + c) % 4])
    lw = max(2, int(s * 0.012))
    for i in range(n + 1):
        x = s * 0.13 + pitch * i
        d.line([x, s * 0.13, x, s * 0.87], fill=(0, 160, 230, 255), width=lw)
        d.line([s * 0.13, x, s * 0.87, x], fill=(0, 160, 230, 255), width=lw)
    return im


if __name__ == "__main__":
    big = draw(1024)
    big.resize((256, 256), Image.LANCZOS).save(os.path.join(ROOT, "glycoslide", "resources", "icon.png"))
    big.save(os.path.join(ROOT, "packaging", "glycoslide.ico"),
             sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("icons written")
