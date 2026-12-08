"""Make the app icons from the MudddMafia badge with "WALKIE PROGRAMMER" written on it.

A build tool for the PC, not part of the app: it needs Pillow (``pip install pillow``) and the Impact font that
ships with Windows. Run from the repository root:

    python packaging/make_icon.py             everything below
    python packaging/make_icon.py windows     only the Windows icon, from the app-logo.png already made

Input:  android/branding/muddmafia-round.png   (the badge as supplied, square, white background)
Output: android/branding/app-logo.png          (the badge with the words, cut to its circle, nothing outside it)
        android/branding/badge-round.png       (the badge without the words, cut to its circle)
        android/app/src/main/res/drawable-*dpi/ic_launcher_foreground.png   (adaptive icon foreground, 108 dp)
        android/app/src/main/res/mipmap-*dpi/ic_launcher.png                (plain icon for Android 7)
        walkie_programmer/ui/app.ico           (Windows: title bar, taskbar and Desktop shortcut)

Only the circle is kept: the white square the artwork sits on is cut away. The adaptive icon's background is the
ring's own black (res/values/ic_launcher_background.xml), so a launcher that shows a rounded square shows black
corners, never white.
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "android" / "branding" / "muddmafia-round.png"
MASTER = ROOT / "android" / "branding" / "app-logo.png"
PLAIN = ROOT / "android" / "branding" / "badge-round.png"
RES = ROOT / "android" / "app" / "src" / "main" / "res"
# in the Tk UI's folder, which the Android build leaves out, so the phone app does not carry it
WINDOWS_ICON = ROOT / "walkie_programmer" / "ui" / "app.ico"
WINDOWS_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)   # what Explorer, the title bar and the taskbar ask for

WORDS = "WALKIE PROGRAMMER"
CREAM = (217, 203, 176, 255)      # the colour of "MUDDD" in the badge
BLACK = (14, 12, 10, 255)
FONTS = (r"C:\Windows\Fonts\impact.ttf", r"C:\Windows\Fonts\ariblk.ttf", r"C:\Windows\Fonts\arialbd.ttf")

# Geometry in the 1254 px badge, as fractions of its side. The ring's outer edge was measured on the artwork:
# top 39 px, bottom 1221 px, so the centre is (627, 630) and the radius 591; the cut sits a little inside it,
# because the edge is rough.
CENTRE = (0.5000, 0.5024)
CUT_RADIUS = 0.4665
BAND_TOP, BAND_BOTTOM = 0.731, 0.831          # the band under "MAFIA", across the star and the tyre track
BAND_HALF_WIDTH = 0.262
TEXT_WIDTH = 0.455
RING_INNER_RADIUS = 0.405                     # the band is cut to the inside of the ring

DENSITIES = {"mdpi": 1.0, "hdpi": 1.5, "xhdpi": 2.0, "xxhdpi": 3.0, "xxxhdpi": 4.0}
FOREGROUND_DP = 108       # an adaptive icon's layers are 108 dp; launchers show the middle 66 to 72 dp
BADGE_DP = 74             # the circle is a little larger than a round launcher mask: the badge runs edge to edge
LEGACY_DP = 48


def font_fitting(draw: ImageDraw.ImageDraw, width: int) -> ImageFont.FreeTypeFont:
    path = next((f for f in FONTS if Path(f).exists()), None)
    if path is None:
        raise SystemExit("No bold font found (looked for Impact, Arial Black, Arial Bold).")
    size = 10
    while True:
        font = ImageFont.truetype(path, size + 1)
        left, _, right, _ = draw.textbbox((0, 0), WORDS, font=font)
        if right - left > width:
            return ImageFont.truetype(path, size)
        size += 1


def with_words(badge: Image.Image) -> Image.Image:
    w, h = badge.size
    cx = w // 2
    band = Image.new("RGBA", badge.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(band)
    top, bottom = int(h * BAND_TOP), int(h * BAND_BOTTOM)
    half = int(w * BAND_HALF_WIDTH)
    draw.rounded_rectangle((cx - half, top, cx + half, bottom), radius=int(h * 0.012), fill=BLACK)
    font = font_fitting(draw, int(w * TEXT_WIDTH))
    left, upper, right, lower = draw.textbbox((0, 0), WORDS, font=font)
    draw.text((cx - (right - left) // 2 - left, (top + bottom) // 2 - (lower - upper) // 2 - upper), WORDS, font=font, fill=CREAM)
    inside = Image.new("L", badge.size, 0)
    r = int(w * RING_INNER_RADIUS)
    ImageDraw.Draw(inside).ellipse((cx - r, h // 2 - r, cx + r, h // 2 + r), fill=255)
    band.putalpha(Image.composite(band.getchannel("A"), Image.new("L", badge.size, 0), inside))
    return Image.alpha_composite(badge, band)


def circle_only(badge: Image.Image) -> Image.Image:
    """The badge cut to its ring: transparent outside, cropped to the circle's own square."""
    w, h = badge.size
    cx, cy, r = w * CENTRE[0], h * CENTRE[1], w * CUT_RADIUS
    big = 4                                           # the mask is drawn four times larger, for a smooth edge
    mask = Image.new("L", (w * big, h * big), 0)
    ImageDraw.Draw(mask).ellipse(((cx - r) * big, (cy - r) * big, (cx + r) * big, (cy + r) * big), fill=255)
    out = badge.copy()
    out.putalpha(mask.resize((w, h), Image.LANCZOS))
    return out.crop((round(cx - r), round(cy - r), round(cx + r), round(cy + r)))


def on_clear(logo: Image.Image, canvas: int, size: int) -> Image.Image:
    out = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    out.alpha_composite(logo.resize((size, size), Image.LANCZOS), ((canvas - size) // 2, (canvas - size) // 2))
    return out


def windows_icon(logo: Image.Image) -> None:
    """One .ico holding every size, each scaled from the master: Windows then never scales one itself."""
    frames = [logo.resize((n, n), Image.LANCZOS) for n in WINDOWS_SIZES]
    frames[-1].save(WINDOWS_ICON, format="ICO", sizes=[(n, n) for n in WINDOWS_SIZES], append_images=frames[:-1])
    print("wrote", WINDOWS_ICON)


def main() -> None:
    if sys.argv[1:] == ["windows"]:
        windows_icon(Image.open(MASTER).convert("RGBA"))
        return
    badge = Image.open(SOURCE).convert("RGBA")
    logo = circle_only(with_words(badge))
    logo.save(MASTER, optimize=True)
    circle_only(badge).save(PLAIN, optimize=True)
    for name, scale in DENSITIES.items():
        fg = RES / f"drawable-{name}"
        fg.mkdir(parents=True, exist_ok=True)
        on_clear(logo, round(FOREGROUND_DP * scale), round(BADGE_DP * scale)).save(fg / "ic_launcher_foreground.png", optimize=True)
        legacy = RES / f"mipmap-{name}"
        legacy.mkdir(parents=True, exist_ok=True)
        side = round(LEGACY_DP * scale)
        on_clear(logo, side, side).save(legacy / "ic_launcher.png", optimize=True)
    print("wrote", MASTER)
    windows_icon(logo)


if __name__ == "__main__":
    main()
