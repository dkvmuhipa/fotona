import secrets
from datetime import datetime, timedelta, timezone
from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    studio_name: Mapped[str] = mapped_column(String(120), nullable=False, default="Studio Fotona")
    email: Mapped[str] = mapped_column(String(180), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    default_watermark: Mapped[str] = mapped_column(String(120), nullable=False, default="FOTONA PREVIEW")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    galleries: Mapped[list["Gallery"]] = relationship(
        "Gallery", back_populates="owner", cascade="all, delete-orphan"
    )


class Gallery(Base):
    __tablename__ = "galleries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    client_name: Mapped[str] = mapped_column(String(120), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    editor_token: Mapped[str] = mapped_column(
        String(64), unique=True, index=True, default=lambda: secrets.token_urlsafe(16)
    )

    # Mode Galeri: "private" (seleksi klien) | "public" (event marketplace ala FotoYu)
    visibility: Mapped[str] = mapped_column(String(20), default="private", index=True)
    event_category: Mapped[str] = mapped_column(String(50), default="Wisuda")
    event_city: Mapped[str] = mapped_column(String(80), default="Palu")
    event_date: Mapped[str] = mapped_column(String(40), default="2026")
    price_per_photo: Mapped[int] = mapped_column(Integer, default=15000)
    bundle_qty: Mapped[int] = mapped_column(Integer, default=0)  # misal 5 foto
    bundle_price: Mapped[int] = mapped_column(Integer, default=0)  # misal Rp 60.000

    source_type: Mapped[str] = mapped_column(String(20), default="demo")  # "drive" | "demo"
    drive_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    drive_folder_id: Mapped[str | None] = mapped_column(String(120), nullable=True)

    pin_code: Mapped[str | None] = mapped_column(String(12), nullable=True)
    min_select: Mapped[int] = mapped_column(Integer, default=1)
    max_select: Mapped[int] = mapped_column(Integer, default=20)  # 0 = tanpa batas
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: utcnow() + timedelta(days=14)
    )

    watermark_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    watermark_text: Mapped[str] = mapped_column(String(120), default="FOTONA PREVIEW")
    watermark_style: Mapped[str] = mapped_column(String(20), default="diagonal")  # diagonal | center | bottom
    theme: Mapped[str] = mapped_column(String(20), default="editorial")

    is_locked: Mapped[bool] = mapped_column(Boolean, default=False)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    client_summary_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_public_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    owner: Mapped["User"] = relationship("User", back_populates="galleries")
    photos: Mapped[list["Photo"]] = relationship(
        "Photo", back_populates="gallery", cascade="all, delete-orphan", order_by="Photo.filename"
    )
    selections: Mapped[list["Selection"]] = relationship(
        "Selection", back_populates="gallery", cascade="all, delete-orphan"
    )
    orders: Mapped[list["Order"]] = relationship(
        "Order", back_populates="gallery", cascade="all, delete-orphan", order_by="Order.created_at.desc()"
    )


class Photo(Base):
    __tablename__ = "photos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    gallery_id: Mapped[int] = mapped_column(ForeignKey("galleries.id"), nullable=False, index=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    subfolder: Mapped[str] = mapped_column(String(160), default="Utama")
    file_ext: Mapped[str] = mapped_column(String(16), default="JPG")
    file_size_bytes: Mapped[int] = mapped_column(Integer, default=0)

    drive_file_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    drive_web_link: Mapped[str | None] = mapped_column(Text, nullable=True)
    thumbnail_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    local_path: Mapped[str | None] = mapped_column(Text, nullable=True)

    gallery: Mapped["Gallery"] = relationship("Gallery", back_populates="photos")
    selection: Mapped["Selection | None"] = relationship(
        "Selection", back_populates="photo", uselist=False, cascade="all, delete-orphan"
    )


class Selection(Base):
    __tablename__ = "selections"
    __table_args__ = (UniqueConstraint("gallery_id", "photo_id", name="uq_gallery_photo_selection"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    gallery_id: Mapped[int] = mapped_column(ForeignKey("galleries.id"), nullable=False, index=True)
    photo_id: Mapped[int] = mapped_column(ForeignKey("photos.id"), nullable=False, index=True)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    gallery: Mapped["Gallery"] = relationship("Gallery", back_populates="selections")
    photo: Mapped["Photo"] = relationship("Photo", back_populates="selection")


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    order_code: Mapped[str] = mapped_column(
        String(32), unique=True, index=True, default=lambda: "FTN-" + secrets.token_hex(4).upper()
    )
    gallery_id: Mapped[int] = mapped_column(ForeignKey("galleries.id"), nullable=False, index=True)
    buyer_name: Mapped[str] = mapped_column(String(120), nullable=False)
    buyer_whatsapp: Mapped[str] = mapped_column(String(40), nullable=False)
    buyer_email: Mapped[str | None] = mapped_column(String(180), nullable=True)

    photo_count: Mapped[int] = mapped_column(Integer, default=0)
    subtotal_amount: Mapped[int] = mapped_column(Integer, default=0)
    discount_amount: Mapped[int] = mapped_column(Integer, default=0)
    total_amount: Mapped[int] = mapped_column(Integer, default=0)

    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)  # pending | paid
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    gallery: Mapped["Gallery"] = relationship("Gallery", back_populates="orders")
    items: Mapped[list["OrderItem"]] = relationship(
        "OrderItem", back_populates="order", cascade="all, delete-orphan"
    )


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), nullable=False, index=True)
    photo_id: Mapped[int] = mapped_column(ForeignKey("photos.id"), nullable=False, index=True)
    unit_price: Mapped[int] = mapped_column(Integer, default=0)

    order: Mapped["Order"] = relationship("Order", back_populates="items")
    photo: Mapped["Photo"] = relationship("Photo")
