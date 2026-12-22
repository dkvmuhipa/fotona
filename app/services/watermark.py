import hashlib
import io
import math
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from app.config import CACHE_DIR, DEMO_DIR, MAX_CACHE_FILES


DEMO_SCENES = [
    ("DSC_0001.JPG", "Prosesi", "Wisuda · Panggung Utama", (24, 52, 46), (176, 134, 92), "85mm f/1.8 · ISO 400"),
    ("DSC_0002.JPG", "Prosesi", "Pemindahan Tali Toga", (34, 42, 62), (212, 168, 118), "50mm f/1.4 · ISO 320"),
    ("DSC_0003.JPG", "Prosesi", "Senyum Kelulusan", (48, 38, 36), (224, 185, 146), "85mm f/1.8 · ISO 200"),
    ("DSC_0004.JPG", "Prosesi", "Salim & Doa", (28, 48, 52), (190, 155, 120), "35mm f/1.8 · ISO 500"),
    ("DSC_0005.JPG", "Prosesi", "Lempar Toga Bersama", (22, 58, 72), (235, 198, 132), "24mm f/2.8 · ISO 100"),
    ("DSC_0006.JPG", "Prosesi", "Potret Editorial Kampus", (42, 46, 38), (205, 178, 138), "85mm f/2.0 · ISO 160"),
    ("DSC_0007.JPG", "Keluarga", "Potret Keluarga Inti", (54, 40, 34), (228, 188, 148), "50mm f/2.2 · ISO 250"),
    ("DSC_0008.JPG", "Keluarga", "Bersama Ibu & Ayah", (36, 44, 38), (214, 180, 142), "50mm f/1.8 · ISO 200"),
    ("DSC_0009.JPG", "Keluarga", "Buket Bunga & Toga", (58, 36, 46), (238, 194, 178), "85mm f/1.8 · ISO 320"),
    ("DSC_0010.JPG", "Keluarga", "Candid Tawa Keluarga", (30, 50, 44), (210, 190, 152), "35mm f/2.0 · ISO 400"),
    ("DSC_0011.JPG", "Keluarga", "Golden Hour Halaman", (68, 42, 26), (242, 190, 118), "85mm f/1.4 · ISO 100"),
    ("DSC_0012.JPG", "Keluarga", "Foto Penutup Studio", (26, 32, 36), (196, 172, 144), "50mm f/2.8 · ISO 100"),
]


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/calibri.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _prune_cache_if_needed() -> None:
    """Batasi jumlah file di CACHE_DIR dengan menghapus file terlama jika melewati MAX_CACHE_FILES."""
    try:
        files = list(CACHE_DIR.glob("*.jpg"))
        if len(files) <= MAX_CACHE_FILES:
            return
        files.sort(key=lambda p: p.stat().st_mtime)
        excess = len(files) - MAX_CACHE_FILES
        for old_file in files[:excess]:
            try:
                old_file.unlink(missing_ok=True)
            except OSError:
                continue
    except OSError:
        return


def ensure_demo_images() -> list[dict]:
    """Generate 12 sampel foto editorial di storage/demo jika belum ada."""
    results = []
    for idx, (filename, subfolder, caption, c1, c2, exif) in enumerate(DEMO_SCENES, start=1):
        out_path = DEMO_DIR / filename
        if not out_path.exists():
            width, height = (900, 1125) if idx % 3 != 0 else (1125, 840)
            img = Image.new("RGB", (width, height), c1)
            draw = ImageDraw.Draw(img, "RGBA")

            # Smooth vertical editorial gradient
            for y in range(height):
                t = y / max(height - 1, 1)
                r = int(c1[0] * (1 - t * 0.55) + c2[0] * (t * 0.55))
                g = int(c1[1] * (1 - t * 0.55) + c2[1] * (t * 0.55))
                b = int(c1[2] * (1 - t * 0.55) + c2[2] * (t * 0.55))
                draw.line([(0, y), (width, y)], fill=(r, g, b))

            # Soft sunlit bokeh / studio lighting orbs
            overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            odraw = ImageDraw.Draw(overlay, "RGBA")
            for k in range(5):
                angle = (idx * 1.1 + k * 1.35)
                cx = int(width * (0.2 + 0.6 * ((math.sin(angle) + 1) / 2)))
                cy = int(height * (0.18 + 0.52 * ((math.cos(angle * 0.8) + 1) / 2)))
                rad = int(min(width, height) * (0.12 + 0.05 * (k % 3)))
                odraw.ellipse(
                    (cx - rad, cy - rad, cx + rad, cy + rad),
                    fill=(255, 245, 225, 36 if k % 2 == 0 else 22),
                )
            overlay = overlay.filter(ImageFilter.GaussianBlur(radius=38))
            img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")

            # Editorial subject silhouette & framing lines
            draw = ImageDraw.Draw(img, "RGBA")
            cx, cy = width // 2, int(height * 0.45)
            head_r = int(min(width, height) * 0.11)
            draw.ellipse(
                (cx - head_r, cy - head_r * 1.6, cx + head_r, cy + head_r * 0.4),
                fill=(255, 255, 255, 28),
                outline=(255, 255, 255, 65),
                width=2,
            )
            shoulder_w = int(min(width, height) * 0.28)
            shoulder_h = int(min(width, height) * 0.24)
            draw.pieslice(
                (cx - shoulder_w, cy + int(head_r * 0.35), cx + shoulder_w, cy + int(head_r * 0.35) + shoulder_h * 2),
                start=180,
                end=360,
                fill=(255, 255, 255, 24),
                outline=(255, 255, 255, 55),
                width=2,
            )

            # Subtle viewfinder corner brackets
            pad = 42
            ln = 28
            col = (255, 255, 255, 95)
            for (x0, y0, dx, dy) in [
                (pad, pad, ln, ln),
                (width - pad, pad, -ln, ln),
                (pad, height - pad, ln, -ln),
                (width - pad, height - pad, -ln, -ln),
            ]:
                draw.line([(x0, y0), (x0 + dx, y0)], fill=col, width=2)
                draw.line([(x0, y0), (x0, y0 + dy)], fill=col, width=2)

            # Subtle bottom label
            font_lg = _load_font(30)
            font_sm = _load_font(20)
            draw.rectangle([(0, height - 135), (width, height)], fill=(10, 18, 16, 120))
            draw.text((44, height - 108), caption, fill=(250, 248, 242, 235), font=font_lg)
            draw.text((44, height - 66), f"{subfolder}  ·  {exif}", fill=(200, 241, 105, 220), font=font_sm)

            img.save(out_path, format="JPEG", quality=88)

        results.append(
            {
                "filename": filename,
                "subfolder": subfolder,
                "file_ext": "JPG",
                "file_size_bytes": out_path.stat().st_size,
                "local_path": str(out_path),
            }
        )
    return results


def apply_watermark(
    image_bytes: bytes,
    watermark_text: str,
    style: str = "diagonal",
    max_width: int = 1200,
) -> bytes:
    """Bakar watermark langsung ke gambar di sisi server (anti Inspect Element)."""
    img = Image.open(io.BytesIO(image_bytes)).convert("RGBA")

    if img.width > max_width:
        ratio = max_width / float(img.width)
        new_h = max(1, int(img.height * ratio))
        img = img.resize((max_width, new_h), Image.Resampling.LANCZOS)

    w, h = img.size
    text = (watermark_text or "FOTONA PREVIEW").strip()
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))

    if style == "center":
        font_size = max(22, int(w * 0.055))
        font = _load_font(font_size)
        draw = ImageDraw.Draw(overlay, "RGBA")
        bbox = draw.textbbox((0, 0), text, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        x, y = (w - tw) // 2, (h - th) // 2
        pad_x, pad_y = 26, 14
        draw.rounded_rectangle(
            [(x - pad_x, y - pad_y), (x + tw + pad_x, y + th + pad_y)],
            radius=12,
            fill=(15, 61, 50, 95),
            outline=(255, 255, 255, 110),
            width=2,
        )
        draw.text((x + 2, y + 2), text, font=font, fill=(0, 0, 0, 110))
        draw.text((x, y), text, font=font, fill=(255, 255, 255, 195))

    elif style == "bottom":
        font_size = max(18, int(w * 0.032))
        font = _load_font(font_size)
        draw = ImageDraw.Draw(overlay, "RGBA")
        bbox = draw.textbbox((0, 0), text, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        x, y = w - tw - 28, h - th - 24
        draw.rounded_rectangle(
            [(x - 16, y - 10), (x + tw + 16, y + th + 10)],
            radius=8,
            fill=(12, 24, 20, 135),
        )
        draw.text((x, y), text, font=font, fill=(255, 255, 255, 215))

    else:
        # Diagonal repeating grid (default — paling aman dari crop)
        diag = int(math.hypot(w, h)) + 40
        tile_layer = Image.new("RGBA", (diag, diag), (0, 0, 0, 0))
        tdraw = ImageDraw.Draw(tile_layer, "RGBA")
        font_size = max(18, int(w * 0.038))
        font = _load_font(font_size)
        bbox = tdraw.textbbox((0, 0), text, font=font)
        tw, th = max(1, bbox[2] - bbox[0]), max(1, bbox[3] - bbox[1])
        step_x = tw + int(w * 0.16)
        step_y = th + int(h * 0.14)

        for row, y in enumerate(range(0, tile_layer.height, step_y)):
            offset_x = (step_x // 2) if (row % 2 == 1) else 0
            for x in range(-step_x, tile_layer.width, step_x):
                tdraw.text((x + offset_x + 1, y + 1), text, font=font, fill=(0, 0, 0, 58))
                tdraw.text((x + offset_x, y), text, font=font, fill=(255, 255, 255, 92))

        rotated = tile_layer.rotate(30, resample=Image.Resampling.BILINEAR)
        cx, cy = rotated.width // 2, rotated.height // 2
        cropped = rotated.crop((cx - w // 2, cy - h // 2, cx - w // 2 + w, cy - h // 2 + h))
        overlay = cropped

    combined = Image.alpha_composite(img, overlay).convert("RGB")
    out = io.BytesIO()
    combined.save(out, format="JPEG", quality=84, optimize=True)
    return out.getvalue()


def get_cached_preview(
    cache_key_parts: tuple,
    source_bytes_loader,
    watermark_enabled: bool,
    watermark_text: str,
    watermark_style: str,
    max_width: int = 900,
) -> bytes:
    """Ambil preview dari disk cache atau render + simpan ke cache."""
    raw_key = "|".join(str(p) for p in cache_key_parts)
    digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:24]
    cache_file = CACHE_DIR / f"{digest}.jpg"
    if cache_file.exists():
        return cache_file.read_bytes()

    source_bytes = source_bytes_loader()
    if watermark_enabled:
        rendered = apply_watermark(
            source_bytes,
            watermark_text=watermark_text,
            style=watermark_style,
            max_width=max_width,
        )
    else:
        img = Image.open(io.BytesIO(source_bytes)).convert("RGB")
        if img.width > max_width:
            ratio = max_width / float(img.width)
            img = img.resize((max_width, max(1, int(img.height * ratio))), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=86, optimize=True)
        rendered = buf.getvalue()

    cache_file.write_bytes(rendered)
    _prune_cache_if_needed()
    return rendered
