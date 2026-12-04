"""Build the Walkie Programmer user guide for Android as a phone-shaped PDF.

A tool for the PC, not part of the app. It needs reportlab and Pillow, and the Impact and Consolas fonts that ship
with Windows. Run from the repository root:

    python docs/guide/make_guide.py "dist/Walkie Programmer 0.4.3/Walkie Programmer - User guide.pdf"

The screens are real captures of the app (docs/guide/screens and video/copy-a-radio/assets/screens), taken on the
emulator with the debug build's demo radio; the debug-only words "(demo radio)" are painted out of the cable line.
"""
import sys
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw
from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph

ROOT = Path(__file__).resolve().parent.parent.parent
GUIDE = ROOT / "docs" / "guide" / "screens"
FLOW = ROOT / "video" / "copy-a-radio" / "assets" / "screens"
LOGO = ROOT / "android" / "branding" / "app-logo.png"
BADGE = ROOT / "android" / "branding" / "badge-round.png"
VERSION = "0.5.0"

W, H = 360, 640            # points: a 9:16 page, so a page fills a phone screen
M = 22                     # side margin
BG, PANEL, BORDER = HexColor("#0b0f14"), HexColor("#111822"), HexColor("#1f2b3a")
TEXT, DIM = HexColor("#c7d2de"), HexColor("#7d8da0")
GREEN, CYAN, CREAM, OLIVE = HexColor("#3dff8f"), HexColor("#2ad4ff"), HexColor("#d9cbb0"), HexColor("#6b7340")

pdfmetrics.registerFont(TTFont("Head", r"C:\Windows\Fonts\impact.ttf"))
pdfmetrics.registerFont(TTFont("Mono", r"C:\Windows\Fonts\consola.ttf"))
pdfmetrics.registerFont(TTFont("MonoB", r"C:\Windows\Fonts\consolab.ttf"))
pdfmetrics.registerFontFamily("Mono", normal="Mono", bold="MonoB", italic="Mono", boldItalic="MonoB")

BODY = ParagraphStyle("body", fontName="Mono", fontSize=10.4, leading=14.2, textColor=TEXT, alignment=TA_LEFT,
                      leftIndent=12, bulletIndent=0, spaceAfter=5.5)
LEAD = ParagraphStyle("lead", parent=BODY, leftIndent=0, fontSize=10.8, leading=14.8, spaceAfter=8)
CAP = ParagraphStyle("cap", fontName="Mono", fontSize=7.6, leading=9.6, textColor=DIM, alignment=1)


def g(text: str) -> str:
    """Mark the app's own words (buttons, screen names): bold green."""
    return f'<font name="MonoB" color="#3dff8f">{text}</font>'


def screen(path: Path, home: bool = False) -> ImageReader:
    """A screenshot ready for the page; on a home screen the debug-only "(demo radio)" is painted out."""
    im = Image.open(path).convert("RGB")
    if home and im.size == (1080, 2400):
        ImageDraw.Draw(im).rectangle((278, 186, 560, 232), fill=im.getpixel((16, 208)))
    im = im.resize((432, 960), Image.LANCZOS)
    buf = BytesIO()
    im.save(buf, "PNG", optimize=True)
    buf.seek(0)
    return ImageReader(buf)


def round_logo(path: Path, size: int) -> ImageReader:
    """The badge, which packaging/make_icon.py has already cut to its circle (nothing outside it)."""
    im = Image.open(path).convert("RGBA").resize((size, size), Image.LANCZOS)   # already cut to its circle
    buf = BytesIO()
    im.save(buf, "PNG")
    buf.seek(0)
    return ImageReader(buf)


def callouts(c: canvas.Canvas, rows, y_top: float) -> None:
    """Numbered panels for a page without screens."""
    h, gap = 62, 10
    y = y_top - 8
    for big, head, line in rows:
        y -= h
        c.setFillColor(PANEL)
        c.rect(M, y, W - 2 * M, h, stroke=0, fill=1)
        c.setFillColor(GREEN)
        c.rect(M, y, 5, h, stroke=0, fill=1)
        c.setFillColor(CREAM)
        c.setFont("Head", 34)
        c.drawString(M + 16, y + 17, big)
        c.setFont("Head", 19)
        c.drawString(M + 52, y + 33, head.upper())
        c.setFillColor(TEXT)
        c.setFont("Mono", 8.6)
        c.drawString(M + 52, y + 16, line)
        y -= gap


def page_frame(c: canvas.Canvas, topic: str, number: int) -> None:
    c.setFillColor(BG)
    c.rect(0, 0, W, H, stroke=0, fill=1)
    # faint grid, like the video
    c.setStrokeColor(HexColor("#101a24"))
    c.setLineWidth(0.6)
    for x in range(0, W, 30):
        c.line(x, 0, x, H)
    for y in range(0, H, 30):
        c.line(0, y, W, y)
    # top bar
    c.drawImage(round_logo(BADGE, 160), M, H - 46, 26, 26, mask="auto")
    c.setFillColor(CYAN)
    c.setFont("MonoB", 10.5)
    c.drawString(M + 33, H - 37, "WALKIE PROGRAMMER")
    c.setFillColor(DIM)
    c.setFont("Mono", 8)
    c.drawRightString(W - M, H - 37, topic)
    c.setStrokeColor(BORDER)
    c.setLineWidth(1.2)
    c.line(M, H - 52, W - M, H - 52)
    # bottom bar
    c.line(M, 30, W - M, 30)
    c.setFillColor(DIM)
    c.setFont("Mono", 7.6)
    c.drawString(M, 18, f"User guide · Android · version {VERSION}")
    c.setFillColor(GREEN)
    c.drawRightString(W - M, 18, f"{number:02d}")


def title(c: canvas.Canvas, tag: str, words: str, y: float) -> float:
    """The green tag and the big title; returns the y under them."""
    c.setFont("MonoB", 8.5)
    tw = c.stringWidth(tag, "MonoB", 8.5)
    c.setFillColor(GREEN)
    c.rect(M, y - 13, tw + 12, 15, stroke=0, fill=1)
    c.setFillColor(HexColor("#06110b"))
    c.drawString(M + 6, y - 9.5, tag)
    y -= 22
    size = 31
    lines, line = [], ""
    for word in words.upper().split():
        trial = (line + " " + word).strip()
        if c.stringWidth(trial, "Head", size) > W - 2 * M:
            lines.append(line)
            line = word
        else:
            line = trial
    lines.append(line)
    c.setFillColor(CREAM)
    c.setFont("Head", size)
    for ln in lines:
        y -= size * 0.98
        c.drawString(M, y, ln)
    return y - 12


def paragraphs(c: canvas.Canvas, items, y: float) -> float:
    for kind, text in items:
        if kind == "lead":
            p = Paragraph(text, LEAD)
        else:
            p = Paragraph(text, BODY, bulletText="›")
        _, h = p.wrap(W - 2 * M, 1000)
        p.drawOn(c, M, y - h)
        if kind != "lead":      # the olive rule the app's lists do not have, but the video's do
            c.setFillColor(GREEN)
        y -= h + (LEAD.spaceAfter if kind == "lead" else BODY.spaceAfter)
    return y


def pictures(c: canvas.Canvas, shots, y_top: float) -> None:
    """One or two screens side by side in the room between y_top and the bottom bar, each with a caption."""
    if not shots:
        return
    room = y_top - 44
    cap_h = 22
    n = len(shots)
    gap = 14
    h = min(room - cap_h, 330)
    w = h * 0.45
    if n * w + (n - 1) * gap > W - 2 * M:
        w = (W - 2 * M - (n - 1) * gap) / n
        h = w / 0.45
    total = n * w + (n - 1) * gap
    x = (W - total) / 2
    y = 40 + cap_h + (room - cap_h - h) / 2
    for img, caption in shots:
        c.setFillColor(HexColor("#05080b"))
        c.roundRect(x - 4, y - 4, w + 8, h + 8, 9, stroke=0, fill=1)
        c.drawImage(img, x, y, w, h)
        c.setStrokeColor(BORDER)
        c.setLineWidth(1)
        c.roundRect(x - 4, y - 4, w + 8, h + 8, 9, stroke=1, fill=0)
        p = Paragraph(caption, CAP)
        _, ph = p.wrap(w + 8, 40)
        p.drawOn(c, x - 4, y - 8 - ph)
        x += w + gap


def content():
    s, f = GUIDE, FLOW
    # The Bluetooth screens are captured from a real phone; the page stands without them until they exist.
    BT_SHOTS = [(screen(s / name, home=home), caption) for name, home, caption in (
        ("bluetooth-sheet.png", False, "Radios nearby"), ("bluetooth-home.png", False, "Bluetooth is chosen"),
    ) if (s / name).exists()]
    return [
        ("START", "What you need", "before you start", [
            ("lead", "Walkie Programmer reads, edits, copies and backs up handheld radios from an Android phone. No account. No internet needed."),
            ("b", f"An {g('Android phone')} (Android 7 or later) with a USB-C port."),
            ("b", f"An {g('OTG adapter')}, USB-A to USB-C, so the phone can power the cable."),
            ("b", f"The {g('programming cable')} made for your radio (for Baofeng radios, the two-pin USB cable)."),
            ("b", "Your radios, charged and switched on, volume turned up."),
            ("b", "Works with the BF-888SD, BF-V12D, BF-T20D, W31D, M-13 Pro and UV-5R Mini, and several hundred other models through the CHIRP library."),
        ], []),
        ("START", "Install the app", "install", [
            ("b", f"Open the file {g('WalkieProgrammer-' + VERSION + '.apk')} on your phone."),
            ("b", "Android asks whether this source may install apps. Allow it once, then tap Install."),
            ("b", "A later version installs over this one and keeps your radios, backups and plans."),
            ("b", "The app keeps everything on your phone. It uses the internet only if you ask it to update the CHIRP library."),
            ("b", f"The bottom bar has three places: {g('Radios')}, {g('Files')} and {g('Advanced')}."),
        ], [(screen(s / "home.png", home=True), "Radios: your radios and the Read button")]),
        ("RADIOS", "Read a radio", "read", [
            ("b", f"Plug the adapter and cable into the phone, switch the radio on. The top line says {g('Cable: found')}."),
            ("b", f"Tap {g('Read from radio')}. The first time, Android asks to allow USB access: allow it."),
            ("b", "The app finds the radio, reads every channel and saves a backup. A Baofeng 888 takes a few seconds, a UV-5R type under a minute."),
            ("b", f"If nothing answers it stops with {g('The radio is not answering')}. {g('Choose the model')} lets you pick the model yourself."),
            ("b", "Reading never changes the radio."),
        ], [(screen(f / "01-home-empty.png", home=True), "Tap Read from radio"), (screen(f / "03-name-it.png", home=True), "Then name the radio")]),
        ("RADIOS", "Name it, and read it again", "which radio", [
            ("b", "The first time, give the radio a name: it is only a label for you."),
            ("b", f"Next time the app asks {g('Which one?')} and lists your radios of that model, or {g('New radio')}."),
            ("b", "Each radio keeps its own backups. Reading a radio whose channels have not changed adds no new backup."),
        ], [(screen(s / "which-radio.png", home=True), "Which radio was read"), (screen(f / "04-lead-page.png"), "The radio opens on its page")]),
        ("RADIOS", "A radio's page", "the page", [
            ("b", "The name (the pencil renames it), the model and the channel list."),
            ("b", "The green line says where things stand: read and backed up, or edited and not yet written."),
            ("b", f"{g('Write to')} the radio, {g('Copy channels to')} another radio, {g('Load a plan')}, {g('Backups')}."),
            ("b", f"The three dots: {g('Rename')}, {g('Share radio')}, {g('Save as a plan')}, {g('Discard edits')}, {g('Delete radio')}, {g('Close radio')}."),
        ], [(screen(s / "radio-page.png"), "Channels of one radio"), (screen(s / "menu.png"), "The three-dot menu")]),
        ("RADIOS", "Edit channels", "edit", [
            ("b", "Tap a channel to edit it: name, receive and transmit frequency, tones, power, bandwidth, scan skip, transmit off."),
            ("b", "Press and hold a channel, then drag it to move it. The app asks first if that would overwrite a channel."),
            ("b", f"{g('Select')} picks several channels for {g('Bulk edit')}, {g('Move')} or {g('Clear')}. {g('Bulk edit all')} changes every channel at once."),
            ("b", "Edits stay on the phone until you write them."),
        ], [(screen(s / "editor.png"), "The channel editor"), (screen(s / "select.png"), "Select several channels")]),
        ("RADIOS", "Write to the radio", "write", [
            ("b", f"Tap {g('Write to')} the radio's name, plug that radio in, then {g('Write to radio')}."),
            ("b", "The app backs the radio up, writes the channels, then reads them back and checks every one."),
            ("b", f"{g('Verified')} means the radio matches what you sent."),
            ("b", f"If something did not match, {g('Restore previous backup')} is offered."),
            ("b", "Keep the cable in until it has finished. If the wrong radio is plugged in, the app refuses."),
        ], [(screen(f / "12-write-confirm.png"), "What a write does"), (screen(f / "14-verified.png"), "Verified")]),
        ("RADIOS", "Without a cable: Bluetooth", "bluetooth", [
            ("lead", "Some radios can be programmed over Bluetooth. The UV-5R Mini is one: reading and writing both work without a cable."),
            ("b", f"On the radio: {g('Menu')}, then {g('Wireless CPS')}, set it to {g('ON')}. Keep the radio within a metre or two of the phone."),
            ("b", f"On Radios, tap {g('Use Bluetooth instead')}. The first time, Android asks to allow Nearby devices: allow it."),
            ("b", f"{g('Radios nearby')} lists the radios it hears. Tap yours. The top line now says {g('Bluetooth:')} and the radio's name."),
            ("b", f"{g('Read from radio')} and {g('Write to')} then work exactly as with the cable: backup first, write, read back, {g('Verified')}."),
            ("b", "A write goes only to the radio you read over Bluetooth. A different radio is refused."),
            ("b", "Tap the top line to pick another radio or to go back to the cable. Radios that cannot be written over Bluetooth say so and ask for the cable."),
        ], BT_SHOTS),
        ("RADIOS", "Copy one radio to another", "copy", [
            ("b", "Read both radios first, so both are in the app."),
            ("b", f"Tap {g('Copy channels between radios')} on Radios, or {g('Copy channels to')} on a radio's page."),
            ("b", "Choose the radio to copy from, the radio to copy to, and the channel to start at."),
            ("b", "The app says which channels will be overwritten and asks before it copies."),
            ("b", "Then open the second radio and write it. Nothing changes on a radio until you write."),
        ], [(screen(f / "09-copy-sheet.png", home=True), "From, to, starting at"), (screen(f / "11-copied-page.png"), "Copied: now write it")]),
        ("PLANS", "Load a channel plan", "plans", [
            ("lead", "A plan is a set of channels that fits any radio. Three come with the app: Group plan, PMR446 channels 1-16 and Vertel Team Talky."),
            ("b", f"After a read, a radio without the Group plan is asked {g('Load Group plan onto this radio?')} Tap {g('Load')}, or {g('Not now')}."),
            ("b", f"{g('Load a plan')} on a radio's page lists every plan."),
            ("b", "The preview shows what lands, what it replaces and what the radio cannot hold, such as a 17th channel on a 16-channel radio."),
            ("b", f"{g('Apply')}, then write the radio as usual."),
        ], [(screen(s / "offer.png"), "The question after a read"), (screen(s / "plan-preview.png"), "The preview before Apply")]),
        ("PLANS", "The Plans screen", "plans", [
            ("b", f"{g('Files')}, then {g('Channel plans')}: every plan with its channel count and version."),
            ("b", f"Tap a plan to see its channels. {g('Load onto a radio')} asks which radio."),
            ("b", f"{g('Select')} some channels, then {g('Copy selected to a radio')} to add just those."),
            ("b", f"{g('Share')} sends a plan as a file. {g('Delete')} removes a plan you added; built-in plans stay."),
            ("b", f"{g('Import a plan')} opens a .walkieplan file. A newer version of a plan you have asks before it replaces it."),
        ], [(screen(s / "plans.png"), "Channel plans"), (screen(s / "plan-page.png"), "One plan's channels")]),
        ("PLANS", "Make and share a plan", "plans", [
            ("b", f"On a radio's page: the three dots, then {g('Save as a plan')}."),
            ("b", f"{g('A new plan')} saves that radio's channels under a name you give."),
            ("b", f"{g('A new version of')} saves them as the next version of a plan you already have."),
            ("b", "Make new versions from a radio that shows channel names and has more than 16 channels. One person should make the versions for a group."),
            ("b", "Share the plan in your chat. Whoever opens it gets it added, or is asked to replace their older version."),
        ], [(screen(s / "save-plan.png"), "Save as a plan"), (screen(s / "plan-pick.png"), "Pick a plan to load")]),
        ("FILES", "Backups", "backups", [
            ("b", f"{g('Backups')} on a radio's page lists every backup: read, before a write, or received, with its time."),
            ("b", f"{g('Restore')} makes a backup the radio's channels again. It is written only when you press Write."),
            ("b", f"{g('Share')} sends one. {g('Delete')} removes one; a radio's only backup cannot be deleted."),
            ("b", "Every read and every write makes a backup first, so there is always a way back."),
        ], [(screen(s / "backups.png"), "A radio's backups")]),
        ("FILES", "Files", "files", [
            ("b", f"{g('Open a backup or file')}: a backup (.bin), a CHIRP image (.img), a shared radio (.walkie) or channels (.csv)."),
            ("b", f"{g('Save from')} the open radio: a project, a .bin, a CHIRP .img or a CSV."),
            ("b", f"{g('Find saved radios')} lists the radios saved in a folder you choose."),
            ("b", f"{g('Other backups')}: reads you did not file and backups of deleted radios. Add one to a radio, or delete it."),
            ("b", f"{g('Logs and Lab files')}: serial logs, traces and Lab drivers, to share or delete."),
        ], [(screen(s / "files.png"), "Files")]),
        ("FILES", "Share a radio to another phone", "share", [
            ("b", f"On a radio's page: the three dots, then {g('Share radio')}."),
            ("b", "Send the .walkie file with any app: chat, mail or Nearby Share."),
            ("b", "On the other phone, open the file with Walkie Programmer. It is added as a new radio with its channels and one backup."),
            ("b", "It is never merged into a radio that phone already has."),
        ], [(screen(s / "menu.png"), "Share radio is in the menu")]),
        ("ADVANCED", "Lab and the CHIRP library", "advanced", [
            ("b", f"{g('Lab')} is for radios the app cannot read yet: Probe tries every known handshake, Listen records what a radio sends, Traces, Replay, Find fields and Build driver work from recorded sessions."),
            ("b", f"{g('CHIRP library')} is the driver collection used for most radio models. Check for updates, install one (it is tested first and rolled back if anything fails) or roll back."),
            ("b", "Most people never need this screen."),
        ], [(screen(s / "advanced.png"), "Advanced")]),
        ("DETAILS", "Good to know", "details", [
            ("b", f"{g('Cancel')} stops a read at any point. During a write it works only until the writing itself starts."),
            ("b", "When several models answer the same way, the app asks which model yours is. Some models show a one-time notice from the CHIRP library before the first read or write."),
            ("b", f"{g('Discard edits')} throws away changes you have not written. {g('Delete radio')} removes a radio from the app; its backups are kept unless you tick {g('Also delete its backups')}."),
            ("b", f"When you copy to a radio that shows names, you can add a {g('Name prefix')}. Digital channels of a BF-888SD are copied as ordinary channels on the same frequency."),
            ("b", f"In the plan preview, {g('Also clear the channels after it')} empties the rest of the radio, so only the plan remains."),
            ("b", f"Opening a .csv asks which radio, shows what would be added, then adds the channels from the first free one. {g('Export CSV')} saves a radio's channels for a spreadsheet or CHIRP."),
            ("b", "A .walkie or .walkieplan file tapped in another app opens Walkie Programmer and is added."),
            ("b", f"{g('Made by')} at the bottom of every page: tap a name to open its Instagram profile."),
        ], []),
        ("HELP", "If something goes wrong", "help", [
            ("b", f"{g('The radio is not answering')}: radio on, volume up, plug pushed in fully. Then Read again."),
            ("b", f"{g('Stopped answering while it was being read')}: check the plug and tap Try again."),
            ("b", f"{g('The cable stopped working')}: unplug it, plug it back in, Read again."),
            ("b", "A write that was interrupted: the radio's earlier channels are in Backups. Plug in and write again, or restore."),
            ("b", "Nothing is ever written to a radio until you press Write, and every write is checked."),
            ("b", "The Vertel Team Talky cannot be programmed; its channels come as a built-in plan for the other radios."),
        ], []),
    ]


CALLOUTS = {
    "What you need": [
        ("1", "Android phone", "Android 7 or later, USB-C port"),
        ("2", "OTG adapter", "USB-A to USB-C"),
        ("3", "Programming cable", "the USB cable made for your radio"),
    ],
    "If something goes wrong": [
        ("!", "You decide when to write", "nothing changes on a radio until you press Write"),
        ("+", "There is always a backup", "every read and every write saves one first"),
    ],
}


def cover(c: canvas.Canvas) -> None:
    c.setFillColor(BG)
    c.rect(0, 0, W, H, stroke=0, fill=1)
    c.setStrokeColor(HexColor("#101a24"))
    c.setLineWidth(0.6)
    for x in range(0, W, 30):
        c.line(x, 0, x, H)
    for y in range(0, H, 30):
        c.line(0, y, W, y)
    c.drawImage(round_logo(LOGO, 920), (W - 240) / 2, H - 296, 240, 240, mask="auto")
    c.setFillColor(CREAM)
    c.setFont("Head", 46)
    c.drawString(M, 286, "WALKIE")
    c.setFillColor(GREEN)
    c.drawString(M, 240, "PROGRAMMER")
    c.setFillColor(GREEN)
    c.rect(M, 222, W - 2 * M, 2.4, stroke=0, fill=1)
    c.setFillColor(TEXT)
    c.setFont("MonoB", 13)
    c.drawString(M, 196, "User guide for Android")
    c.setFont("Mono", 10.5)
    c.setFillColor(DIM)
    c.drawString(M, 178, f"version {VERSION}")
    p = Paragraph("Read, edit, copy and back up your handheld radios from your phone.", LEAD)
    _, h = p.wrap(W - 2 * M, 200)
    p.drawOn(c, M, 150 - h)
    c.setFillColor(DIM)
    c.setFont("Mono", 9)
    c.drawString(M, 44, "Made by")
    c.setFillColor(GREEN)
    c.setFont("MonoB", 9)
    c.drawString(M + 42, 44, "MudddMafia · Arjun Garewal")
    c.setFillColor(DIM)
    c.setFont("Mono", 8)
    c.drawString(M, 30, "instagram @mudddmafia · @arjungarewal")
    c.linkURL("https://www.instagram.com/mudddmafia", (M + 42, 40, M + 96, 54))
    c.linkURL("https://www.instagram.com/arjungarewal", (M + 108, 40, M + 180, 54))
    c.showPage()


def contents_page(c: canvas.Canvas, pages) -> None:
    page_frame(c, "contents", 2)
    y = title(c, "CONTENTS", "What is in this guide", H - 70)
    c.setFont("Mono", 10.4)
    for i, (tag, words, _, _, _) in enumerate(pages):
        c.setFillColor(GREEN)
        c.setFont("MonoB", 10.4)
        c.drawString(M, y - 12, f"{i + 3:02d}")
        c.setFillColor(TEXT)
        c.setFont("Mono", 10.4)
        c.drawString(M + 26, y - 12, words)
        c.setFillColor(DIM)
        c.setFont("Mono", 7.6)
        c.drawRightString(W - M, y - 12, tag)
        c.linkAbsolute("", f"p{i + 3}", (M, y - 16, W - M, y - 2))
        y -= 19.5
    c.showPage()


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist" / "Walkie Programmer - User guide.pdf"
    out.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(out), pagesize=(W, H))
    c.setTitle("Walkie Programmer: user guide for Android")
    c.setAuthor("MudddMafia · Arjun Garewal")
    pages = content()
    cover(c)
    contents_page(c, pages)
    for i, (tag, words, topic, items, shots) in enumerate(pages):
        n = i + 3
        page_frame(c, topic, n)
        c.bookmarkPage(f"p{n}")
        y = title(c, tag, words, H - 70)
        y = paragraphs(c, items, y)
        pictures(c, shots, y - 4)
        if words in CALLOUTS:
            callouts(c, CALLOUTS[words], y)
        c.showPage()
    c.save()
    print("wrote", out, f"({len(pages) + 2} pages)")


if __name__ == "__main__":
    main()
