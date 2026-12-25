import hmac
import re
import secrets
import time
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, Form, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.auth import (
    clear_session_cookie,
    create_session_cookie,
    get_current_user,
    hash_password,
    verify_password,
)
from app.config import APP_DIR, APP_NAME, COOKIE_SECURE, DEMO_MODE, GOOGLE_DRIVE_API_KEY, SECRET_KEY
from app.database import Base, SessionLocal, engine, get_db
from app.models import Gallery, Order, OrderItem, Photo, Selection, User, utcnow
from app.seed import seed_demo_data
from app.services.drive import (
    extract_drive_folder_id,
    fetch_drive_thumbnail_sync,
    list_drive_folder_recursive,
)
from app.services.sorter import (
    build_capture_one_query,
    build_lightroom_or_query,
    build_lightroom_query,
    build_unix_command_script,
    build_windows_bat_script,
)
from app.services.watermark import clear_photo_cache, ensure_demo_images, get_cached_preview

pin_serializer = URLSafeTimedSerializer(SECRET_KEY, salt="fotona-gallery-pin")
EVENT_CATEGORIES = ["Wisuda", "Lari & Sport", "Konser", "Festival", "Komunitas", "Wedding"]
# shortcut: rate limit PIN di memori per proses; pindah ke Redis saat multi-worker.
_PIN_FAILURES: dict[tuple[str, str], list[float]] = {}
_PIN_MAX_ATTEMPTS = 5
_PIN_WINDOW_SEC = 300


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_demo_data(db)
    finally:
        db.close()
    yield


app = FastAPI(title=f"{APP_NAME} by Gellona", lifespan=lifespan)
templates = Jinja2Templates(directory=str(APP_DIR / "templates"))


def format_idr(amount: int) -> str:
    return f"Rp{int(amount or 0):,}".replace(",", ".")


templates.env.filters["idr"] = format_idr


def calculate_event_pricing(
    photo_count: int, unit_price: int, bundle_qty: int = 0, bundle_price: int = 0
) -> tuple[int, int, int]:
    subtotal = max(0, photo_count) * max(0, unit_price)
    if bundle_qty > 0 and bundle_price > 0 and photo_count >= bundle_qty:
        bundles = photo_count // bundle_qty
        rem = photo_count % bundle_qty
        total = bundles * bundle_price + rem * unit_price
        if total < subtotal:
            return subtotal, subtotal - total, total
    return subtotal, 0, subtotal


def slugify(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return s or f"galeri-{secrets.token_hex(3)}"


def make_unique_slug(db: Session, desired: str) -> str:
    base = slugify(desired)
    candidate = base
    counter = 2
    while db.scalar(select(Gallery.id).where(Gallery.slug == candidate)):
        candidate = f"{base}-{counter}"
        counter += 1
    return candidate


def _is_expired(gallery: Gallery) -> bool:
    now = utcnow()
    expires_at = gallery.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=now.tzinfo)
    return expires_at < now and not gallery.is_public_demo


def _safe_header_filename(name: str) -> str:
    cleaned = re.sub(r'["\r\n;\\]', "_", name or "file")
    return cleaned[:180] or "file"


def _has_pin_access(request: Request, gallery: Gallery) -> bool:
    if not gallery.pin_code or gallery.visibility == "public":
        return True
    token = request.cookies.get(f"fotona_pin_{gallery.id}")
    if not token:
        return False
    try:
        data = pin_serializer.loads(token, max_age=60 * 60 * 24 * 3)
        stored_pin = str(data.get("pin") or "")
        return data.get("gid") == gallery.id and hmac.compare_digest(stored_pin, gallery.pin_code)
    except (BadSignature, SignatureExpired, ValueError, TypeError):
        return False


def _format_size(num_bytes: int) -> str:
    if not num_bytes:
        return "-"
    for unit in ("B", "KB", "MB", "GB"):
        if num_bytes < 1024:
            return f"{num_bytes:.1f} {unit}" if unit != "B" else f"{num_bytes} B"
        num_bytes /= 1024.0
    return f"{num_bytes:.1f} TB"


def _build_whatsapp_message(gallery: Gallery, base_url: str) -> str:
    link = f"{base_url}/g/{gallery.slug}"
    if gallery.visibility == "public":
        lines = [
            f"Halo semuanya! 📸",
            f"Foto-foto *{gallery.title}* ({gallery.event_city}) sudah tersedia di Fotona:",
            "",
            f"🔗 {link}",
            f"💰 Harga mulai {format_idr(gallery.price_per_photo)}/foto",
        ]
        if gallery.bundle_qty > 0 and gallery.bundle_price > 0:
            lines.append(f"🎁 Paket hemat: {gallery.bundle_qty} foto hanya {format_idr(gallery.bundle_price)}!")
        lines.append("\nPilih foto favoritmu langsung dari HP dan unduh file asli tanpa watermark.")
        return "\n".join(lines)

    lines = [
        f"Halo {gallery.client_name} 👋",
        f"Foto *{gallery.title}* sudah siap dipilih di galeri Fotona:",
        "",
        f"🔗 {link}",
    ]
    if gallery.pin_code:
        lines.append(f"🔑 PIN akses: *{gallery.pin_code}*")
    if gallery.max_select > 0:
        lines.append(f"📸 Kuota pilihan: *{gallery.min_select}–{gallery.max_select} foto*")
    else:
        lines.append(f"📸 Minimal pilihan: *{gallery.min_select} foto*")
    lines.extend(
        [
            "",
            "Langsung ketuk foto untuk memilih dan tulis catatan edit per foto (tanpa perlu buat akun). Terima kasih!",
        ]
    )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# LANDING & EXPLORE EVENT PUBLIK
# ---------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
def landing_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    demo_gallery = db.scalar(select(Gallery).where(Gallery.slug == "demo-wisuda"))
    public_events = list(
        db.scalars(
            select(Gallery)
            .where(Gallery.visibility == "public")
            .options(selectinload(Gallery.owner), selectinload(Gallery.photos))
            .order_by(Gallery.created_at.desc())
            .limit(4)
        )
    )
    total_galleries = db.scalar(select(func.count(Gallery.id))) or 0
    total_photos = db.scalar(select(func.count(Photo.id))) or 0
    return templates.TemplateResponse(
        request,
        "landing.html",
        {
            "user": user,
            "demo_gallery": demo_gallery,
            "public_events": public_events,
            "total_galleries": total_galleries,
            "total_photos": total_photos,
        },
    )


@app.get("/explore", response_class=HTMLResponse)
def explore_events(
    request: Request,
    q: str = Query(""),
    category: str = Query("ALL"),
    db: Session = Depends(get_db),
):
    user = get_current_user(request, db)
    stmt = (
        select(Gallery)
        .join(User, Gallery.user_id == User.id)
        .where(Gallery.visibility == "public")
        .options(selectinload(Gallery.owner), selectinload(Gallery.photos))
    )
    if category and category != "ALL":
        stmt = stmt.where(func.lower(Gallery.event_category) == category.lower())
    if q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Gallery.title.ilike(pattern),
                Gallery.event_city.ilike(pattern),
                Gallery.event_category.ilike(pattern),
                User.studio_name.ilike(pattern),
            )
        )
    events = list(db.scalars(stmt.order_by(Gallery.created_at.desc())))

    return templates.TemplateResponse(
        request,
        "explore.html",
        {
            "user": user,
            "events": events,
            "categories": EVENT_CATEGORIES,
            "active_category": category,
            "search_query": q,
        },
    )


@app.get("/event/{slug}")
def redirect_event_slug(slug: str):
    return RedirectResponse(f"/g/{slug}", status_code=302)


# ---------------------------------------------------------------------------
# AUTH FOTOGRAFER
# ---------------------------------------------------------------------------

@app.get("/login", response_class=HTMLResponse)
def login_form(request: Request, db: Session = Depends(get_db)):
    if get_current_user(request, db):
        return RedirectResponse("/dashboard", status_code=303)
    return templates.TemplateResponse(request, "auth.html", {"mode": "login", "error": None})


@app.post("/login", response_class=HTMLResponse)
def login_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    if not user or not verify_password(password, user.password_hash):
        return templates.TemplateResponse(
            request,
            "auth.html",
            {"mode": "login", "error": "Email atau kata sandi tidak cocok."},
            status_code=400,
        )
    resp = RedirectResponse("/dashboard", status_code=303)
    create_session_cookie(resp, user.id)
    return resp


@app.get("/register", response_class=HTMLResponse)
def register_form(request: Request, db: Session = Depends(get_db)):
    if get_current_user(request, db):
        return RedirectResponse("/dashboard", status_code=303)
    return templates.TemplateResponse(request, "auth.html", {"mode": "register", "error": None})


@app.post("/register", response_class=HTMLResponse)
def register_submit(
    request: Request,
    full_name: str = Form(...),
    studio_name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    clean_email = email.strip().lower()
    if len(password) < 6:
        return templates.TemplateResponse(
            request,
            "auth.html",
            {"mode": "register", "error": "Kata sandi minimal 6 karakter."},
            status_code=400,
        )
    if db.scalar(select(User.id).where(User.email == clean_email)):
        return templates.TemplateResponse(
            request,
            "auth.html",
            {"mode": "register", "error": "Email sudah terdaftar. Silakan masuk."},
            status_code=400,
        )
    studio = studio_name.strip() or full_name.strip()
    user = User(
        full_name=full_name.strip(),
        studio_name=studio,
        email=clean_email,
        password_hash=hash_password(password),
        default_watermark=f"{studio.upper()} · PREVIEW",
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    resp = RedirectResponse("/dashboard", status_code=303)
    create_session_cookie(resp, user.id)
    return resp


@app.post("/logout")
def logout():
    resp = RedirectResponse("/", status_code=303)
    clear_session_cookie(resp)
    return resp


# ---------------------------------------------------------------------------
# DASHBOARD FOTOGRAFER
# ---------------------------------------------------------------------------

@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request, db: Session = Depends(get_db), msg: str | None = None):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)

    galleries = list(
        db.scalars(
            select(Gallery)
            .where(Gallery.user_id == user.id)
            .options(
                selectinload(Gallery.photos),
                selectinload(Gallery.selections),
                selectinload(Gallery.orders),
            )
            .order_by(Gallery.created_at.desc())
        )
    )
    gallery_ids = [g.id for g in galleries]
    recent_orders = []
    total_revenue = 0
    if gallery_ids:
        recent_orders = list(
            db.scalars(
                select(Order)
                .where(Order.gallery_id.in_(gallery_ids))
                .options(selectinload(Order.gallery))
                .order_by(Order.created_at.desc())
                .limit(20)
            )
        )
        total_revenue = (
            db.scalar(
                select(func.coalesce(func.sum(Order.total_amount), 0)).where(
                    Order.gallery_id.in_(gallery_ids), Order.status == "paid"
                )
            )
            or 0
        )

    total_photos = sum(len(g.photos) for g in galleries)
    total_selected = sum(len(g.selections) for g in galleries)

    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "user": user,
            "galleries": galleries,
            "recent_orders": recent_orders,
            "total_photos": total_photos,
            "total_selected": total_selected,
            "total_revenue": total_revenue,
            "msg": msg,
            "has_drive_key": bool(GOOGLE_DRIVE_API_KEY),
        },
    )


@app.post("/dashboard/orders/{order_id}/mark-paid")
def mark_order_paid(request: Request, order_id: int, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    order = db.scalar(
        select(Order).where(Order.id == order_id).options(selectinload(Order.gallery))
    )
    if not order or order.gallery.user_id != user.id:
        raise HTTPException(status_code=404)
    order.status = "paid"
    order.paid_at = utcnow()
    db.commit()
    return RedirectResponse("/dashboard?msg=Pesanan+dikonfirmasi+LUNAS.+Pembeli+kini+bisa+unduh+tanpa+watermark.", status_code=303)


@app.post("/dashboard/profile")
def update_profile(
    request: Request,
    studio_name: str = Form(...),
    default_watermark: str = Form(...),
    db: Session = Depends(get_db),
):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    user.studio_name = studio_name.strip() or user.studio_name
    user.default_watermark = default_watermark.strip() or f"{user.studio_name.upper()} · PREVIEW"
    db.commit()
    return RedirectResponse("/dashboard?msg=Profil+studio+dan+watermark+default+diperbarui.", status_code=303)


@app.get("/dashboard/new", response_class=HTMLResponse)
def new_gallery_form(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    return templates.TemplateResponse(
        request,
        "gallery_new.html",
        {
            "user": user,
            "error": None,
            "has_drive_key": bool(GOOGLE_DRIVE_API_KEY),
            "categories": EVENT_CATEGORIES,
        },
    )


@app.post("/dashboard/new", response_class=HTMLResponse)
async def create_gallery(
    request: Request,
    visibility: str = Form("private"),
    title: str = Form(...),
    client_name: str = Form("Publik"),
    custom_slug: str = Form(""),
    event_category: str = Form("Wisuda"),
    event_city: str = Form("Palu"),
    event_date: str = Form("2026"),
    price_per_photo: int = Form(15000),
    bundle_qty: int = Form(5),
    bundle_price: int = Form(60000),
    source_type: str = Form("demo"),
    drive_url: str = Form(""),
    drive_api_key_override: str = Form(""),
    pin_code: str = Form(""),
    min_select: int = Form(2),
    max_select: int = Form(10),
    active_days: int = Form(14),
    watermark_enabled: str | None = Form(None),
    watermark_text: str = Form(""),
    watermark_style: str = Form("diagonal"),
    theme: str = Form("editorial"),
    db: Session = Depends(get_db),
):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)

    is_public = visibility == "public"
    slug = make_unique_slug(db, custom_slug or (title if is_public else f"{client_name}-{title}"))
    wm_enabled = True if is_public else (watermark_enabled == "on")
    wm_text = watermark_text.strip() or user.default_watermark
    clean_pin = None if is_public else (re.sub(r"\D+", "", pin_code.strip())[:8] or None)

    photos_payload: list[dict] = []
    folder_id: str | None = None
    form_error: str | None = None

    if source_type == "drive":
        folder_id = extract_drive_folder_id(drive_url)
        if not folder_id:
            form_error = "Link folder Google Drive tidak valid. Pastikan formatnya mengandung '/folders/ID_FOLDER'."
        else:
            try:
                photos_payload = await list_drive_folder_recursive(
                    folder_id, api_key=drive_api_key_override.strip() or None
                )
            except Exception as exc:
                form_error = str(exc)
            else:
                if not photos_payload:
                    form_error = "Tidak ada file foto/RAW yang ditemukan di folder Google Drive tersebut."
    else:
        photos_payload = ensure_demo_images()

    if form_error:
        return templates.TemplateResponse(
            request,
            "gallery_new.html",
            {
                "user": user,
                "error": form_error,
                "has_drive_key": bool(GOOGLE_DRIVE_API_KEY),
                "categories": EVENT_CATEGORIES,
            },
            status_code=400,
        )

    gallery = Gallery(
        user_id=user.id,
        title=title.strip(),
        client_name=(client_name.strip() or "Publik / Peserta Event") if is_public else client_name.strip(),
        slug=slug,
        visibility="public" if is_public else "private",
        event_category=event_category.strip() or "Wisuda",
        event_city=event_city.strip() or "Palu",
        event_date=event_date.strip() or "2026",
        price_per_photo=max(1000, price_per_photo) if is_public else 0,
        bundle_qty=max(0, bundle_qty) if is_public else 0,
        bundle_price=max(0, bundle_price) if is_public else 0,
        source_type="drive" if source_type == "drive" else "demo",
        drive_url=drive_url.strip() or None,
        drive_folder_id=folder_id,
        pin_code=clean_pin,
        min_select=1 if is_public else max(0, min_select),
        max_select=0 if is_public else max(0, max_select),
        expires_at=utcnow() + timedelta(days=max(1, min(active_days, 180))),
        watermark_enabled=wm_enabled,
        watermark_text=wm_text,
        watermark_style=watermark_style if watermark_style in {"diagonal", "center", "bottom"} else "diagonal",
        theme=theme if theme in {"editorial", "klasik", "hangat"} else "editorial",
    )
    db.add(gallery)
    db.flush()

    for item in photos_payload:
        db.add(
            Photo(
                gallery_id=gallery.id,
                filename=item["filename"],
                subfolder=item.get("subfolder", "Utama"),
                file_ext=item.get("file_ext", "JPG"),
                file_size_bytes=item.get("file_size_bytes", 0),
                drive_file_id=item.get("drive_file_id"),
                drive_web_link=item.get("drive_web_link"),
                thumbnail_url=item.get("thumbnail_url"),
                local_path=item.get("local_path"),
            )
        )

    db.commit()
    return RedirectResponse(f"/dashboard/galleries/{gallery.id}?msg=Galeri+berhasil+dibuat!", status_code=303)


@app.get("/dashboard/galleries/{gallery_id}", response_class=HTMLResponse)
def manage_gallery(request: Request, gallery_id: int, db: Session = Depends(get_db), msg: str | None = None):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)

    gallery = db.scalar(
        select(Gallery)
        .where(Gallery.id == gallery_id, Gallery.user_id == user.id)
        .options(
            selectinload(Gallery.photos).selectinload(Photo.selection),
            selectinload(Gallery.selections).selectinload(Selection.photo),
            selectinload(Gallery.orders),
        )
    )
    if not gallery:
        raise HTTPException(status_code=404, detail="Galeri tidak ditemukan.")

    origin = str(request.base_url).rstrip("/")
    client_url = f"{origin}/g/{gallery.slug}"
    editor_url = f"{origin}/e/{gallery.editor_token}"
    wa_message = _build_whatsapp_message(gallery, origin)
    wa_link = f"https://wa.me/?text={quote(wa_message)}"

    return templates.TemplateResponse(
        request,
        "gallery_manage.html",
        {
            "user": user,
            "gallery": gallery,
            "client_url": client_url,
            "editor_url": editor_url,
            "wa_message": wa_message,
            "wa_link": wa_link,
            "msg": msg,
        },
    )


@app.post("/dashboard/galleries/{gallery_id}/toggle-lock")
def toggle_lock_gallery(request: Request, gallery_id: int, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    gallery = db.scalar(select(Gallery).where(Gallery.id == gallery_id, Gallery.user_id == user.id))
    if not gallery:
        raise HTTPException(status_code=404)
    gallery.is_locked = not gallery.is_locked
    db.commit()
    status_txt = "Galeri+dikunci." if gallery.is_locked else "Klien+diizinkan+mengubah+pilihan+kembali."
    return RedirectResponse(f"/dashboard/galleries/{gallery_id}?msg={status_txt}", status_code=303)


@app.post("/dashboard/galleries/{gallery_id}/settings")
def update_gallery_settings(
    request: Request,
    gallery_id: int,
    watermark_enabled: str | None = Form(None),
    watermark_text: str = Form(""),
    watermark_style: str = Form("diagonal"),
    pin_code: str = Form(""),
    max_select: int = Form(10),
    db: Session = Depends(get_db),
):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    gallery = db.scalar(select(Gallery).where(Gallery.id == gallery_id, Gallery.user_id == user.id))
    if not gallery:
        raise HTTPException(status_code=404)

    gallery.watermark_enabled = watermark_enabled == "on"
    gallery.watermark_text = watermark_text.strip() or user.default_watermark
    if watermark_style in {"diagonal", "center", "bottom"}:
        gallery.watermark_style = watermark_style
    gallery.pin_code = re.sub(r"\D+", "", pin_code.strip())[:8] or None
    gallery.max_select = max(0, max_select)
    db.commit()
    return RedirectResponse(f"/dashboard/galleries/{gallery_id}?msg=Pengaturan+watermark+%26+akses+diperbarui.", status_code=303)


@app.post("/dashboard/galleries/{gallery_id}/delete")
def delete_gallery(request: Request, gallery_id: int, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    gallery = db.scalar(
        select(Gallery)
        .where(Gallery.id == gallery_id, Gallery.user_id == user.id)
        .options(selectinload(Gallery.photos))
    )
    if not gallery:
        raise HTTPException(status_code=404)
    photo_ids = [p.id for p in gallery.photos]
    db.delete(gallery)
    db.commit()
    clear_photo_cache(photo_ids)
    return RedirectResponse("/dashboard?msg=Galeri+telah+dihapus.", status_code=303)


# ---------------------------------------------------------------------------
# GALERI KLIEN PRIVAT & GALERI EVENT PUBLIK (MARKETPLACE)
# ---------------------------------------------------------------------------

@app.get("/g/{slug}", response_class=HTMLResponse)
def client_gallery_page(request: Request, slug: str, db: Session = Depends(get_db)):
    gallery = db.scalar(
        select(Gallery)
        .where(Gallery.slug == slug)
        .options(
            selectinload(Gallery.owner),
            selectinload(Gallery.photos).selectinload(Photo.selection),
        )
    )
    if not gallery:
        raise HTTPException(status_code=404, detail="Galeri tidak ditemukan.")

    is_expired = _is_expired(gallery)

    subfolders = sorted({p.subfolder for p in gallery.photos})
    photos_data = [
        {
            "id": p.id,
            "filename": p.filename,
            "subfolder": p.subfolder,
            "ext": p.file_ext,
            "size": _format_size(p.file_size_bytes),
            "thumb": f"/media/preview/{p.id}?size=grid",
            "full": f"/media/preview/{p.id}?size=full",
            "selected": p.selection is not None if gallery.visibility != "public" else False,
            "note": p.selection.note if (p.selection and gallery.visibility != "public") else "",
        }
        for p in gallery.photos
    ]

    # Jika mode Event Publik (ala FotoYu), render halaman marketplace + keranjang belanja
    if gallery.visibility == "public":
        return templates.TemplateResponse(
            request,
            "public_event.html",
            {
                "gallery": gallery,
                "is_expired": is_expired,
                "photos_data": photos_data,
                "subfolders": subfolders,
            },
        )

    if not _has_pin_access(request, gallery):
        return templates.TemplateResponse(
            request,
            "client_gallery.html",
            {
                "gallery": gallery,
                "needs_pin": True,
                "pin_error": None,
                "is_expired": is_expired,
                "photos_data": [],
                "subfolders": [],
                "origin": str(request.base_url).rstrip("/"),
            },
        )

    return templates.TemplateResponse(
        request,
        "client_gallery.html",
        {
            "gallery": gallery,
            "needs_pin": False,
            "pin_error": None,
            "is_expired": is_expired,
            "photos_data": photos_data,
            "subfolders": subfolders,
            "origin": str(request.base_url).rstrip("/"),
        },
    )


@app.post("/g/{slug}/verify-pin", response_class=HTMLResponse)
def verify_gallery_pin(
    request: Request,
    slug: str,
    pin: str = Form(...),
    db: Session = Depends(get_db),
):
    gallery = db.scalar(select(Gallery).where(Gallery.slug == slug).options(selectinload(Gallery.owner)))
    if not gallery:
        raise HTTPException(status_code=404)

    if _is_expired(gallery):
        return templates.TemplateResponse(
            request,
            "client_gallery.html",
            {
                "gallery": gallery,
                "needs_pin": True,
                "pin_error": "Masa aktif galeri ini sudah berakhir.",
                "is_expired": True,
                "photos_data": [],
                "subfolders": [],
                "origin": str(request.base_url).rstrip("/"),
            },
            status_code=403,
        )

    client_ip = request.client.host if request.client else "unknown"
    fail_key = (client_ip, slug)
    now_ts = time.monotonic()
    recent_fails = [t for t in _PIN_FAILURES.get(fail_key, []) if now_ts - t < _PIN_WINDOW_SEC]
    if len(recent_fails) >= _PIN_MAX_ATTEMPTS:
        _PIN_FAILURES[fail_key] = recent_fails
        return templates.TemplateResponse(
            request,
            "client_gallery.html",
            {
                "gallery": gallery,
                "needs_pin": True,
                "pin_error": "Terlalu banyak percobaan PIN salah. Tunggu beberapa menit lalu coba lagi.",
                "is_expired": False,
                "photos_data": [],
                "subfolders": [],
                "origin": str(request.base_url).rstrip("/"),
            },
            status_code=429,
        )

    if gallery.pin_code and not hmac.compare_digest(pin.strip(), gallery.pin_code):
        recent_fails.append(now_ts)
        _PIN_FAILURES[fail_key] = recent_fails
        return templates.TemplateResponse(
            request,
            "client_gallery.html",
            {
                "gallery": gallery,
                "needs_pin": True,
                "pin_error": "PIN yang kamu masukkan salah. Coba cek kembali pesan WhatsApp dari fotografer.",
                "is_expired": False,
                "photos_data": [],
                "subfolders": [],
                "origin": str(request.base_url).rstrip("/"),
            },
            status_code=400,
        )

    _PIN_FAILURES.pop(fail_key, None)
    resp = RedirectResponse(f"/g/{slug}", status_code=303)
    token = pin_serializer.dumps({"gid": gallery.id, "pin": gallery.pin_code})
    resp.set_cookie(
        key=f"fotona_pin_{gallery.id}",
        value=token,
        max_age=60 * 60 * 24 * 3,
        httponly=True,
        samesite="lax",
        secure=COOKIE_SECURE,
    )
    return resp


class SelectionItemPayload(BaseModel):
    photo_id: int
    note: str = ""


class SubmitSelectionPayload(BaseModel):
    items: list[SelectionItemPayload]
    summary_note: str = ""


@app.post("/api/g/{slug}/submit")
def submit_client_selection(
    request: Request,
    slug: str,
    payload: SubmitSelectionPayload,
    db: Session = Depends(get_db),
):
    gallery = db.scalar(
        select(Gallery)
        .where(Gallery.slug == slug)
        .options(selectinload(Gallery.photos), selectinload(Gallery.selections))
    )
    if not gallery:
        raise HTTPException(status_code=404, detail="Galeri tidak ditemukan.")
    if not _has_pin_access(request, gallery):
        raise HTTPException(status_code=403, detail="Akses PIN diperlukan.")
    if gallery.is_locked and not gallery.is_public_demo:
        raise HTTPException(status_code=400, detail="Pilihan galeri ini sudah dikunci. Hubungi fotografer untuk membuka kembali.")

    valid_ids = {p.id for p in gallery.photos}
    cleaned_items: dict[int, str] = {}
    for item in payload.items:
        if item.photo_id in valid_ids:
            cleaned_items[item.photo_id] = item.note.strip()[:500]

    count = len(cleaned_items)
    if count < gallery.min_select:
        raise HTTPException(
            status_code=400,
            detail=f"Minimal pilih {gallery.min_select} foto (saat ini baru {count}).",
        )
    if gallery.max_select > 0 and count > gallery.max_select:
        raise HTTPException(
            status_code=400,
            detail=f"Maksimal {gallery.max_select} foto (saat ini {count}).",
        )

    for existing in list(gallery.selections):
        db.delete(existing)
    db.flush()

    for pid, note in cleaned_items.items():
        db.add(Selection(gallery_id=gallery.id, photo_id=pid, note=note))

    gallery.client_summary_note = payload.summary_note.strip()[:1000] or None
    gallery.submitted_at = utcnow()
    if not gallery.is_public_demo:
        gallery.is_locked = True
    db.commit()

    return JSONResponse(
        {
            "ok": True,
            "selected_count": count,
            "is_locked": gallery.is_locked,
            "editor_demo_url": f"/e/{gallery.editor_token}" if gallery.is_public_demo else None,
        }
    )


# ---------------------------------------------------------------------------
# CHECKOUT EVENT PUBLIK & UNDUH TANPA WATERMARK
# ---------------------------------------------------------------------------

class PublicCheckoutPayload(BaseModel):
    photo_ids: list[int]
    buyer_name: str
    buyer_whatsapp: str
    buyer_email: str = ""


@app.post("/api/g/{slug}/checkout")
def checkout_public_event(
    slug: str,
    payload: PublicCheckoutPayload,
    db: Session = Depends(get_db),
):
    gallery = db.scalar(
        select(Gallery)
        .where(Gallery.slug == slug, Gallery.visibility == "public")
        .options(selectinload(Gallery.photos))
    )
    if not gallery:
        raise HTTPException(status_code=404, detail="Event publik tidak ditemukan.")
    if _is_expired(gallery):
        raise HTTPException(status_code=403, detail="Masa aktif event ini sudah berakhir.")

    buyer_name = payload.buyer_name.strip()
    buyer_wa = payload.buyer_whatsapp.strip()
    if not buyer_name or len(buyer_wa) < 8:
        raise HTTPException(status_code=400, detail="Isi nama lengkap dan nomor WhatsApp aktif.")

    valid_ids = {p.id for p in gallery.photos}
    unique_photo_ids = [pid for pid in dict.fromkeys(payload.photo_ids) if pid in valid_ids]
    if not unique_photo_ids:
        raise HTTPException(status_code=400, detail="Keranjang foto masih kosong.")

    subtotal, discount, total = calculate_event_pricing(
        len(unique_photo_ids),
        gallery.price_per_photo,
        gallery.bundle_qty,
        gallery.bundle_price,
    )

    order = Order(
        gallery_id=gallery.id,
        buyer_name=buyer_name[:120],
        buyer_whatsapp=buyer_wa[:40],
        buyer_email=payload.buyer_email.strip()[:180] or None,
        photo_count=len(unique_photo_ids),
        subtotal_amount=subtotal,
        discount_amount=discount,
        total_amount=total,
        status="pending",
    )
    db.add(order)
    db.flush()

    for pid in unique_photo_ids:
        db.add(OrderItem(order_id=order.id, photo_id=pid, unit_price=gallery.price_per_photo))

    db.commit()
    db.refresh(order)

    return JSONResponse(
        {
            "ok": True,
            "order_code": order.order_code,
            "total_amount": order.total_amount,
            "order_url": f"/order/{order.order_code}",
        }
    )


@app.get("/order/{order_code}", response_class=HTMLResponse)
def order_detail_page(request: Request, order_code: str, db: Session = Depends(get_db)):
    order = db.scalar(
        select(Order)
        .where(Order.order_code == order_code)
        .options(
            selectinload(Order.gallery).selectinload(Gallery.owner),
            selectinload(Order.items).selectinload(OrderItem.photo),
        )
    )
    if not order:
        raise HTTPException(status_code=404, detail="Pesanan tidak ditemukan.")

    return templates.TemplateResponse(
        request,
        "order_detail.html",
        {
            "order": order,
            "gallery": order.gallery,
            "format_size": _format_size,
        },
    )


@app.post("/order/{order_code}/simulate-pay")
def simulate_order_payment(order_code: str, db: Session = Depends(get_db)):
    order = db.scalar(
        select(Order).where(Order.order_code == order_code).options(selectinload(Order.gallery))
    )
    if not order:
        raise HTTPException(status_code=404)
    if not (DEMO_MODE or order.gallery.is_public_demo):
        raise HTTPException(
            status_code=403,
            detail="Simulasi pembayaran hanya tersedia untuk galeri demo.",
        )
    order.status = "paid"
    order.paid_at = utcnow()
    db.commit()
    return RedirectResponse(f"/order/{order_code}", status_code=303)


@app.get("/order/{order_code}/download/{photo_id}")
def download_purchased_photo(order_code: str, photo_id: int, db: Session = Depends(get_db)):
    order = db.scalar(
        select(Order)
        .where(Order.order_code == order_code)
        .options(selectinload(Order.items).selectinload(OrderItem.photo))
    )
    if not order:
        raise HTTPException(status_code=404, detail="Pesanan tidak ditemukan.")
    if order.status != "paid":
        raise HTTPException(status_code=403, detail="Pembayaran belum lunas. Selesaikan pembayaran terlebih dahulu.")

    match = next((it.photo for it in order.items if it.photo_id == photo_id), None)
    if not match:
        raise HTTPException(status_code=404, detail="Foto tidak termasuk dalam pesanan ini.")

    if match.drive_web_link:
        return RedirectResponse(match.drive_web_link, status_code=302)
    if match.local_path and Path(match.local_path).exists():
        return FileResponse(match.local_path, filename=match.filename, media_type="image/jpeg")
    raise HTTPException(status_code=404, detail="File asli tidak tersedia.")


# ---------------------------------------------------------------------------
# MEDIA PROXY DENGAN SERVER-SIDE WATERMARK (PILLOW)
# ---------------------------------------------------------------------------

@app.get("/media/preview/{photo_id}")
def serve_watermarked_preview(
    request: Request,
    photo_id: int,
    size: str = Query("grid"),
    db: Session = Depends(get_db),
):
    photo = db.scalar(
        select(Photo).where(Photo.id == photo_id).options(selectinload(Photo.gallery))
    )
    if not photo or not photo.gallery:
        raise HTTPException(status_code=404, detail="Foto tidak ditemukan.")

    gallery = photo.gallery
    current_user = get_current_user(request, db)
    is_owner = current_user is not None and current_user.id == gallery.user_id
    if not is_owner:
        if _is_expired(gallery):
            raise HTTPException(status_code=403, detail="Masa aktif galeri telah berakhir.")
        if not _has_pin_access(request, gallery):
            raise HTTPException(status_code=403, detail="Akses PIN diperlukan untuk melihat foto ini.")

    max_width = 1400 if size == "full" else 760

    def _load_source() -> bytes:
        if photo.local_path and Path(photo.local_path).exists():
            return Path(photo.local_path).read_bytes()
        if photo.drive_file_id:
            return fetch_drive_thumbnail_sync(photo.drive_file_id, photo.thumbnail_url)
        raise HTTPException(status_code=404, detail="Sumber gambar tidak tersedia.")

    try:
        rendered = get_cached_preview(
            cache_key_parts=(
                "v1",
                photo.id,
                gallery.watermark_enabled,
                gallery.watermark_text,
                gallery.watermark_style,
                max_width,
            ),
            source_bytes_loader=_load_source,
            watermark_enabled=gallery.watermark_enabled,
            watermark_text=gallery.watermark_text,
            watermark_style=gallery.watermark_style,
            max_width=max_width,
            photo_id=photo.id,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Gagal memproses preview: {exc}")

    safe_name = _safe_header_filename(photo.filename)
    return Response(
        content=rendered,
        media_type="image/jpeg",
        headers={
            "Cache-Control": "private, max-age=3600" if gallery.visibility != "public" else "public, max-age=3600",
            "Content-Disposition": f'inline; filename="preview-{safe_name}"',
        },
    )


# ---------------------------------------------------------------------------
# HALAMAN EDITOR & SORTIR FILE MASTER
# ---------------------------------------------------------------------------

@app.get("/e/{editor_token}", response_class=HTMLResponse)
def editor_view(request: Request, editor_token: str, db: Session = Depends(get_db)):
    gallery = db.scalar(
        select(Gallery)
        .where(Gallery.editor_token == editor_token)
        .options(
            selectinload(Gallery.owner),
            selectinload(Gallery.selections).selectinload(Selection.photo),
        )
    )
    if not gallery:
        raise HTTPException(status_code=404, detail="Link editor tidak ditemukan.")

    selected_items = sorted(gallery.selections, key=lambda s: s.photo.filename)
    filenames = [s.photo.filename for s in selected_items]

    return templates.TemplateResponse(
        request,
        "editor_view.html",
        {
            "gallery": gallery,
            "selected_items": selected_items,
            "lr_space_query": build_lightroom_query(filenames),
            "lr_or_query": build_lightroom_or_query(filenames),
            "c1_query": build_capture_one_query(filenames),
            "bat_preview": build_windows_bat_script(gallery.title, filenames),
            "unix_preview": build_unix_command_script(gallery.title, filenames),
            "format_size": _format_size,
        },
    )


@app.get("/e/{editor_token}/download/bat")
def download_bat_script(editor_token: str, db: Session = Depends(get_db)):
    gallery = db.scalar(
        select(Gallery)
        .where(Gallery.editor_token == editor_token)
        .options(selectinload(Gallery.selections).selectinload(Selection.photo))
    )
    if not gallery:
        raise HTTPException(status_code=404)
    filenames = sorted(s.photo.filename for s in gallery.selections)
    script = build_windows_bat_script(gallery.title, filenames)
    return Response(
        content=script.encode("utf-8"),
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="fotona-sortir-{_safe_header_filename(gallery.slug)}.bat"'},
    )


@app.get("/e/{editor_token}/download/command")
def download_unix_script(editor_token: str, db: Session = Depends(get_db)):
    gallery = db.scalar(
        select(Gallery)
        .where(Gallery.editor_token == editor_token)
        .options(selectinload(Gallery.selections).selectinload(Selection.photo))
    )
    if not gallery:
        raise HTTPException(status_code=404)
    filenames = sorted(s.photo.filename for s in gallery.selections)
    script = build_unix_command_script(gallery.title, filenames)
    return Response(
        content=script.encode("utf-8"),
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="fotona-sortir-{_safe_header_filename(gallery.slug)}.command"'},
    )


@app.get("/e/{editor_token}/original/{photo_id}")
def editor_download_original(editor_token: str, photo_id: int, db: Session = Depends(get_db)):
    gallery = db.scalar(select(Gallery).where(Gallery.editor_token == editor_token))
    if not gallery:
        raise HTTPException(status_code=404)
    photo = db.scalar(select(Photo).where(Photo.id == photo_id, Photo.gallery_id == gallery.id))
    if not photo:
        raise HTTPException(status_code=404)

    if photo.drive_web_link:
        return RedirectResponse(photo.drive_web_link, status_code=302)
    if photo.local_path and Path(photo.local_path).exists():
        return FileResponse(photo.local_path, filename=photo.filename, media_type="image/jpeg")
    raise HTTPException(status_code=404, detail="File asli tidak ditemukan.")
