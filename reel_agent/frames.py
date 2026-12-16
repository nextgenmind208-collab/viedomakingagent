"""Compose each 1080x1920 scene frame: blurred background, screenshot card, caption text."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1080, 1920
FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
]


def font(size: int) -> ImageFont.FreeTypeFont:
    for p in FONT_CANDIDATES:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default(size=size)  # Pillow >= 10.1


def clean(text: str) -> str:
    """Drop emoji and symbols the font can't draw (they render as empty boxes)."""
    return "".join(c for c in text if ord(c) < 0x2600).strip()


def wrap(draw, text, fnt, max_w):
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if draw.textlength(trial, font=fnt) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def draw_text_block(draw, text, box, max_size, min_size=38, align_v="center"):
    """Fit text into box=(x0,y0,x1,y1), shrinking the font until it fits. Centered, outlined."""
    x0, y0, x1, y1 = box
    text = clean(text)
    if not text:
        return
    size = max_size
    while True:
        fnt = font(size)
        lines = wrap(draw, text, fnt, x1 - x0)
        line_h = int(size * 1.18)
        if line_h * len(lines) <= (y1 - y0) or size <= min_size:
            break
        size -= 4
    total = line_h * len(lines)
    y = y0 + ((y1 - y0 - total) // 2 if align_v == "center" else 0)
    for ln in lines:
        w = draw.textlength(ln, font=fnt)
        draw.text(
            ((x0 + x1 - w) / 2, y), ln, font=fnt, fill="white",
            stroke_width=max(3, size // 16), stroke_fill=(0, 0, 0),
        )
        y += line_h


def _background(shot: Image.Image) -> Image.Image:
    scale = max(W / shot.width, H / shot.height)
    bg = shot.resize((int(shot.width * scale) + 1, int(shot.height * scale) + 1), Image.LANCZOS)
    left, top = (bg.width - W) // 2, (bg.height - H) // 2
    bg = bg.crop((left, top, left + W, top + H)).filter(ImageFilter.GaussianBlur(45))
    return Image.eval(bg.convert("RGB"), lambda v: int(v * 0.45))


def make_frame(shot_path, text, kind, layout, out_path, app_name="", domain=""):
    shot = Image.open(shot_path).convert("RGB")
    bg = _background(shot)
    draw = ImageDraw.Draw(bg)

    if kind == "outro":
        draw_text_block(draw, app_name, (70, 640, 1010, 1000), 130)
        draw_text_block(draw, text or "Link in description", (70, 1020, 1010, 1180), 64)
        if domain:
            draw_text_block(draw, domain, (70, 1200, 1010, 1290), 46, min_size=30)
    else:
        # screenshot card
        cw = 936 if layout == "phone" else 984
        ch = int(cw * shot.height / shot.width)
        max_ch = 1400
        card = shot.resize((cw, ch), Image.LANCZOS)
        if ch > max_ch:
            card, ch = card.crop((0, 0, cw, max_ch)), max_ch
        x = (W - cw) // 2
        y = 320 if layout == "phone" else 320 + (max_ch - ch) // 2
        mask = Image.new("L", (cw, ch), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, cw - 1, ch - 1], 36, fill=255)
        bg.paste(card, (x, y), mask)
        draw.rounded_rectangle([x, y, x + cw - 1, y + ch - 1], 36, outline=(255, 255, 255), width=4)
        # caption above the card (keeps clear of the bottom UI of Reels / Shorts)
        draw_text_block(draw, text, (70, 100, 1010, 300), 88 if kind == "hook" else 70)

    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    bg.save(out_path)
    return out_path
