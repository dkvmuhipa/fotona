import os
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

os.environ.setdefault("SECRET_KEY", "test-secret-key-fotona-audit-1234567890")
_tmp_db = Path(tempfile.gettempdir()) / "fotona_test_audit.db"
if _tmp_db.exists():
    _tmp_db.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp_db.as_posix()}"

from fastapi.testclient import TestClient  # noqa: E402

from app.auth import hash_password  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import (  # noqa: E402
    _PIN_FAILURES,
    _safe_header_filename,
    app,
    calculate_event_pricing,
)
from app.models import Gallery, Order, OrderItem, Photo, User, utcnow  # noqa: E402
from app.services.sorter import build_unix_command_script, build_windows_bat_script  # noqa: E402


class AuditFixesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Base.metadata.create_all(bind=engine)
        cls.client = TestClient(app)
        db = SessionLocal()
        try:
            owner = User(
                full_name="Owner Test",
                studio_name="Test Studio",
                email="owner@test.id",
                password_hash=hash_password("secret123"),
                default_watermark="TEST",
            )
            db.add(owner)
            db.flush()

            priv = Gallery(
                user_id=owner.id,
                title="Private PIN Gallery",
                client_name="Klien",
                slug="priv-pin-test",
                visibility="private",
                pin_code="1234",
                is_public_demo=False,
                expires_at=utcnow() + timedelta(days=7),
            )
            expired_pub = Gallery(
                user_id=owner.id,
                title="Expired Public Event",
                client_name="Publik",
                slug="expired-pub-test",
                visibility="public",
                price_per_photo=10000,
                is_public_demo=False,
                expires_at=utcnow() - timedelta(days=1),
            )
            active_pub = Gallery(
                user_id=owner.id,
                title="Active Public Event",
                client_name="Publik",
                slug="active-pub-test",
                visibility="public",
                price_per_photo=15000,
                bundle_qty=3,
                bundle_price=40000,
                is_public_demo=False,
                expires_at=utcnow() + timedelta(days=7),
            )
            db.add_all([priv, expired_pub, active_pub])
            db.flush()

            priv_photo = Photo(
                gallery_id=priv.id,
                filename="IMG_001.JPG",
                drive_file_id="fake",
            )
            xss_photo = Photo(
                gallery_id=active_pub.id,
                filename="</script><script>alert(1)</script>.JPG",
                drive_file_id="fake2",
            )
            expired_photo = Photo(
                gallery_id=expired_pub.id,
                filename="EXP_001.JPG",
                drive_file_id="fake3",
            )
            db.add_all([priv_photo, xss_photo, expired_photo])
            db.flush()

            # 25 paid orders to verify dashboard revenue sums ALL orders, not just last 20
            for i in range(25):
                o = Order(
                    order_code=f"FTN-T{i:04d}",
                    gallery_id=active_pub.id,
                    buyer_name="Buyer",
                    buyer_whatsapp="081234567890",
                    photo_count=1,
                    subtotal_amount=15000,
                    discount_amount=0,
                    total_amount=15000,
                    status="paid",
                )
                db.add(o)
            pending_order = Order(
                order_code="FTN-PEND1",
                gallery_id=active_pub.id,
                buyer_name="Buyer",
                buyer_whatsapp="081234567890",
                photo_count=1,
                subtotal_amount=15000,
                discount_amount=0,
                total_amount=15000,
                status="pending",
            )
            db.add(pending_order)
            db.flush()
            db.add(OrderItem(order_id=pending_order.id, photo_id=xss_photo.id, unit_price=15000))
            db.commit()

            cls.priv_photo_id = priv_photo.id
            cls.expired_photo_id = expired_photo.id
            cls.active_photo_id = xss_photo.id
        finally:
            db.close()

    def setUp(self):
        _PIN_FAILURES.clear()

    def test_bundle_pricing(self):
        self.assertEqual(calculate_event_pricing(2, 15000, 3, 40000), (30000, 0, 30000))
        self.assertEqual(calculate_event_pricing(3, 15000, 3, 40000), (45000, 5000, 40000))
        self.assertEqual(calculate_event_pricing(4, 15000, 3, 40000), (60000, 5000, 55000))

    def test_simulate_pay_blocked_on_real_order(self):
        r = self.client.post("/order/FTN-PEND1/simulate-pay", follow_redirects=False)
        self.assertEqual(r.status_code, 403)

    def test_private_preview_requires_pin(self):
        r = self.client.get(f"/media/preview/{self.priv_photo_id}")
        self.assertEqual(r.status_code, 403)

    def test_pin_rate_limit(self):
        for _ in range(5):
            r = self.client.post("/g/priv-pin-test/verify-pin", data={"pin": "0000"})
            self.assertEqual(r.status_code, 400)
        r = self.client.post("/g/priv-pin-test/verify-pin", data={"pin": "0000"})
        self.assertEqual(r.status_code, 429)

    def test_expired_event_blocks_checkout(self):
        r = self.client.post(
            "/api/g/expired-pub-test/checkout",
            json={
                "photo_ids": [self.expired_photo_id],
                "buyer_name": "Budi",
                "buyer_whatsapp": "081234567890",
            },
        )
        self.assertEqual(r.status_code, 403)

    def test_xss_filename_escaped_in_script(self):
        r = self.client.get("/g/active-pub-test")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("</script><script>alert(1)</script>", r.text)

    def test_sorter_scripts_strip_injection_chars(self):
        bat = build_windows_bat_script('A & calc.exe %PATH%', ['ok" & calc.JPG'])
        self.assertNotIn("&", bat)
        self.assertNotIn("%PATH%", bat)

        sh = build_unix_command_script('Title $(id) `whoami`', ['file$(rm).JPG'])
        self.assertNotIn("$(id)", sh)
        self.assertNotIn("$(rm)", sh)
        self.assertNotIn("`", sh)

    def test_safe_header_filename(self):
        self.assertNotIn('"', _safe_header_filename('a"b\r\nc;d.jpg'))
        self.assertNotIn("\n", _safe_header_filename('a"b\r\nc;d.jpg'))

    def test_dashboard_revenue_sums_all_paid_orders(self):
        login = self.client.post(
            "/login",
            data={"email": "owner@test.id", "password": "secret123"},
            follow_redirects=False,
        )
        self.assertEqual(login.status_code, 303)
        dash = self.client.get("/dashboard")
        self.assertEqual(dash.status_code, 200)
        # 25 * Rp15.000 = Rp375.000 (not 20 * Rp15.000 = Rp300.000)
        self.assertIn("Rp375.000", dash.text)


if __name__ == "__main__":
    unittest.main()
