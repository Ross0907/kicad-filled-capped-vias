"""Generate the toolbar icons and the Plugin Manager icon (needs Pillow).

apply:  a solid via pad under solder mask (no hole).
clear:  an open via (bare annular ring with a drilled hole).
mark:   the masked via with an orange marker ring around it.
unmark: the orange marker ring alone.

Toolbar icons go to pofv_via_3d/icons (24 and 48 px, light and dark themes);
the 64 px Plugin Manager icon goes to resources/icon.png.
"""

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "pofv_via_3d" / "icons"
PCM_ICON = ROOT / "resources" / "icon.png"
KINDS = ("apply", "clear", "mark", "unmark")
MARKER = "#ff9020"

THEMES = {
    # mask green, copper-under-mask, bare copper, hole, outline
    "light": ("#2f6b3a", "#6f8a3a", "#c98a2e", "#202020", "#1b3d22"),
    "dark": ("#4f9a5c", "#9db55a", "#e0a548", "#101010", "#cfe8d3"),
}


def draw(kind: str, theme: str, size: int) -> Image.Image:
    mask, masked_cu, bare_cu, hole, outline = THEMES[theme]
    s = size / 24.0
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    def circle(r, fill):
        c = size / 2
        d.ellipse((c - r * s, c - r * s, c + r * s, c + r * s), fill=fill)

    # Square of solder mask behind the via
    d.rounded_rectangle((1 * s, 1 * s, 23 * s, 23 * s), radius=4 * s, fill=mask,
                        outline=outline, width=max(1, round(1 * s)))

    if kind == "apply":
        # Via pad under mask, no hole: same shade as a masked trace
        d.rectangle((10.5 * s, 1 * s, 13.5 * s, 12 * s), fill=masked_cu)
        circle(7, masked_cu)
    elif kind == "clear":
        # Bare annular ring with an open hole
        circle(7, bare_cu)
        circle(3.5, hole)
    else:
        # Marker ring drawn on a non-fabrication layer around the via
        circle(7, MARKER)
        circle(4.5, masked_cu if kind == "mark" else mask)

    return img


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for kind in KINDS:
        for theme in THEMES:
            for size in (24, 48):
                draw(kind, theme, size).save(OUT / f"{kind}_{theme}_{size}.png")
    PCM_ICON.parent.mkdir(parents=True, exist_ok=True)
    draw("apply", "light", 64).save(PCM_ICON)


if __name__ == "__main__":
    main()
