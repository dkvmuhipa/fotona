from datetime import timedelta
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import hash_password
from app.models import Gallery, Order, OrderItem, Photo, Selection, User, utcnow
from app.services.watermark import ensure_demo_images


def seed_demo_data(db: Session) -> None:
    """Pastikan akun demo, galeri privat '/g/demo-wisuda', dan event publik di '/explore' tersedia."""
    demo_photos = ensure_demo_images()

    demo_user = db.scalar(select(User).where(User.email == "demo@fotona.id"))
    if not demo_user:
        demo_user = User(
            full_name="Tim Gellona Studio",
            studio_name="Gellona Studio",
            email="demo@fotona.id",
            password_hash=hash_password("fotona123"),
            default_watermark="GELLONA STUDIO · PREVIEW",
        )
        db.add(demo_user)
        db.flush()

    # 1. Demo Galeri Privat (alur Studioin)
    demo_gallery = db.scalar(select(Gallery).where(Gallery.slug == "demo-wisuda"))
    if not demo_gallery:
        demo_gallery = Gallery(
            user_id=demo_user.id,
            title="Wisuda · 26 November 2026",
            client_name="Sultan",
            slug="demo-wisuda",
            visibility="private",
            event_category="Wisuda",
            event_city="Palu",
            event_date="26 Nov 2026",
            source_type="demo",
            pin_code=None,
            min_select=2,
            max_select=6,
            expires_at=utcnow() + timedelta(days=30),
            watermark_enabled=True,
            watermark_text="GELLONA STUDIO · PREVIEW",
            watermark_style="diagonal",
            theme="editorial",
            is_public_demo=True,
        )
        db.add(demo_gallery)
        db.flush()

        created_photos = []
        for item in demo_photos:
            p = Photo(
                gallery_id=demo_gallery.id,
                filename=item["filename"],
                subfolder=item["subfolder"],
                file_ext=item["file_ext"],
                file_size_bytes=item["file_size_bytes"],
                local_path=item["local_path"],
            )
            db.add(p)
            created_photos.append(p)
        db.flush()

        if len(created_photos) >= 8:
            db.add(
                Selection(
                    gallery_id=demo_gallery.id,
                    photo_id=created_photos[0].id,
                    note="Tolong wajah sedikit dicerahkan dan warna toga lebih tegas.",
                )
            )
            db.add(
                Selection(
                    gallery_id=demo_gallery.id,
                    photo_id=created_photos[6].id,
                    note="Crop sedikit di sebelah kiri, tone hangat.",
                )
            )

    # 2. Demo Event Publik 1 (Marketplace ala FotoYu — Wisuda Massal)
    pub_event_1 = db.scalar(select(Gallery).where(Gallery.slug == "wisuda-untad-2026"))
    if not pub_event_1:
        pub_event_1 = Gallery(
            user_id=demo_user.id,
            title="Wisuda Akbar Universitas Tadulako 2026",
            client_name="Publik / Peserta Wisuda",
            slug="wisuda-untad-2026",
            visibility="public",
            event_category="Wisuda",
            event_city="Palu",
            event_date="28 Nov 2026",
            price_per_photo=15000,
            bundle_qty=5,
            bundle_price=60000,
            source_type="demo",
            min_select=1,
            max_select=0,
            expires_at=utcnow() + timedelta(days=60),
            watermark_enabled=True,
            watermark_text="FOTONA · GELLONA STUDIO",
            watermark_style="diagonal",
            is_public_demo=True,
        )
        db.add(pub_event_1)
        db.flush()

        pub_photos = []
        for item in demo_photos:
            p = Photo(
                gallery_id=pub_event_1.id,
                filename=item["filename"],
                subfolder=item["subfolder"],
                file_ext=item["file_ext"],
                file_size_bytes=item["file_size_bytes"],
                local_path=item["local_path"],
            )
            db.add(p)
            pub_photos.append(p)
        db.flush()

        # Tambahkan 1 contoh pesanan lunas agar dashboard omzet langsung terlihat
        if len(pub_photos) >= 3:
            sample_order = Order(
                order_code="FTN-DEMO001",
                gallery_id=pub_event_1.id,
                buyer_name="Aulia Rahman",
                buyer_whatsapp="081234567890",
                buyer_email="aulia@example.com",
                photo_count=2,
                subtotal_amount=30000,
                discount_amount=0,
                total_amount=30000,
                status="paid",
                paid_at=utcnow(),
            )
            db.add(sample_order)
            db.flush()
            db.add(OrderItem(order_id=sample_order.id, photo_id=pub_photos[0].id, unit_price=15000))
            db.add(OrderItem(order_id=sample_order.id, photo_id=pub_photos[2].id, unit_price=15000))

    # 3. Demo Event Publik 2 (Festival Budaya & Lari)
    pub_event_2 = db.scalar(select(Gallery).where(Gallery.slug == "palu-heritage-run-2026"))
    if not pub_event_2:
        pub_event_2 = Gallery(
            user_id=demo_user.id,
            title="Palu Heritage Run & Festival Budaya 2026",
            client_name="Peserta & Komunitas",
            slug="palu-heritage-run-2026",
            visibility="public",
            event_category="Lari & Sport",
            event_city="Palu",
            event_date="01 Des 2026",
            price_per_photo=20000,
            bundle_qty=3,
            bundle_price=50000,
            source_type="demo",
            min_select=1,
            max_select=0,
            expires_at=utcnow() + timedelta(days=60),
            watermark_enabled=True,
            watermark_text="FOTONA · PALU HERITAGE RUN",
            watermark_style="diagonal",
            is_public_demo=True,
        )
        db.add(pub_event_2)
        db.flush()

        for item in demo_photos[:8]:
            db.add(
                Photo(
                    gallery_id=pub_event_2.id,
                    filename=item["filename"],
                    subfolder=item["subfolder"],
                    file_ext=item["file_ext"],
                    file_size_bytes=item["file_size_bytes"],
                    local_path=item["local_path"],
                )
            )

    db.commit()
