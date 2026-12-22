import io
import os
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

os.environ.setdefault("APP_ENV", "development")
os.environ.setdefault("SECRET_KEY", "unit-test-secret-key-not-for-production")
os.environ["ALLOW_DEMO_PAYMENT"] = "false"

from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.database as adb
import app.main as amain
from app.auth import hash_password
from app.models import Base, Gallery, Order, OrderItem, Photo, User, utcnow
from app.services.sorter import build_unix_command_script, build_windows_bat_script
from app.services.watermark import apply_watermark


class FotonaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmpdb = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        cls._tmpdb.close()
        cls._db_url = f"sqlite:///{cls._tmpdb.name.replace(os.sep, '/')}"

        adb.engine = create_engine(
            cls._db_url, connect_args={"check_same_thread": False}, future=True
        )
        adb.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=adb.engine)
        Base.metadata.create_all(bind=adb.engine)

        def override_get_db():
            session = adb.SessionLocal()
            try:
                yield session
            finally:
                session.close()

        amain.app.dependency_overrides[adb.get_db] = override_get_db
        cls.client = TestClient(amain.app)

        db = adb.SessionLocal()
        try:
            user = User(
                full_name="Test Photographer",
                studio_name="Test Studio",
                email="test@fotona.local",
                password_hash=hash_password("secret123"),
            )
            db.add(user)
            db.flush()

            g_priv = Gallery(
                user_id=user.id,
                title="Private PIN Gallery",
                client_name="Client A",
                slug="private-pin-test",
                visibility="private",
                pin_code="4321",
                is_public_demo=False,
            )
            g_exp = Gallery(
                user_id=user.id,
                title="Expired Public Event",
                client_name="Public",
                slug="expired-event-test",
                visibility="public",
                expires_at=utcnow() - timedelta(days=2),
                is_public_demo=False,
            )
            g_pub = Gallery(
                user_id=user.id,
                title="Live Public Event",
                client_name="Public",
                slug="live-event-test",
                visibility="public",
                price_per_photo=10000,
                bundle_qty=5,
                bundle_price=40000,
                is_public_demo=False,
            )
            db.add_all([g_priv, g_exp, g_pub])
            db.flush()

            demo_file = amain.ensure_demo_images()[0]["local_path"]
            p_priv = Photo(gallery_id=g_priv.id, filename="DSC_1.JPG", local_path=demo_file)
            p_exp = Photo(gallery_id=g_exp.id, filename="DSC_2.JPG", local_path=demo_file)
            p_xss = Photo(
                gallery_id=g_pub.id,
                filename="bad</script>'name.JPG",
                local_path=demo_file,
            )
            db.add_all([p_priv, p_exp, p_xss])
            db.flush()

            for i in range(25):
                db.add(
                    Order(
                        gallery_id=g_pub.id,
                        buyer_name=f"Buyer {i}",
                        buyer_whatsapp="08123456789",
                        photo_count=1,
                        subtotal_amount=10000,
                        total_amount=10000,
                        status="paid",
                    )
                )

            pending_order = Order(
                gallery_id=g_pub.id,
                buyer_name="Pending Buyer",
                buyer_whatsapp="08123456789",
                photo_count=1,
                subtotal_amount=10000,
                total_amount=10000,
                status="pending",
            )
            db.add(pending_order)
            db.flush()
            db.add(OrderItem(order_id=pending_order.id, photo_id=p_xss.id, unit_price=10000))

            # Private gallery without PIN for quota & lock tests
            g_quota = Gallery(
                user_id=user.id,
                title="Quota Test Gallery",
                client_name="Client B",
                slug="quota-test",
                visibility="private",
                min_select=1,
                max_select=2,
                is_public_demo=False,
            )
            db.add(g_quota)
            db.flush()
            q1 = Photo(gallery_id=g_quota.id, filename="Q_1.JPG", local_path=demo_file)
            q2 = Photo(gallery_id=g_quota.id, filename="Q_2.JPG", local_path=demo_file)
            q3 = Photo(gallery_id=g_quota.id, filename="Q_3.JPG", local_path=demo_file)
            db.add_all([q1, q2, q3])
            db.commit()

            cls.private_photo_id = p_priv.id
            cls.expired_photo_id = p_exp.id
            cls.public_photo_id = p_xss.id
            cls.quota_photo_ids = [q1.id, q2.id, q3.id]
            cls.pending_order_code = pending_order.order_code
            cls.pending_order_id = pending_order.id
        finally:
            db.close()

    @classmethod
    def tearDownClass(cls):
        amain.app.dependency_overrides.clear()
        adb.engine.dispose()
        try:
            Path(cls._tmpdb.name).unlink(missing_ok=True)
        except OSError:
            pass

    def test_pricing_bundle(self):
        subtotal, discount, total = amain.calculate_event_pricing(6, 15000, 5, 60000)
        self.assertEqual((subtotal, discount, total), (90000, 15000, 75000))

    def test_sorter_sanitization(self):
        bad_names = [
            "DSC_0001&calc.exe.JPG",
            "a$(whoami).CR3",
            "b; rm -rf /; .NEF",
            "clean_file-01.JPG",
        ]
        bat = build_windows_bat_script("Test & Title | ^%", bad_names)
        unix = build_unix_command_script("Test $(id) `ls`", bad_names)
        self.assertNotIn("&", bat)
        self.assertNotIn("|", bat.split("for /r")[0])
        self.assertNotIn("$(id)", unix)
        self.assertNotIn("$(whoami)", unix)
        self.assertNotIn("`", unix)
        self.assertNotIn("; rm", unix)
        self.assertIn("clean_file-01.*", bat)
        self.assertIn("clean_file-01.*", unix)

    def test_watermark_styles(self):
        img = Image.new("RGB", (400, 300), (30, 80, 70))
        buf = io.BytesIO()
        img.save(buf, format="JPEG")
        for style in ("diagonal", "center", "bottom"):
            out = apply_watermark(buf.getvalue(), "TEST WM", style=style, max_width=400)
            self.assertGreater(len(out), 100)

    def test_preview_requires_pin(self):
        self.client.cookies.clear()
        resp = self.client.get(f"/media/preview/{self.private_photo_id}")
        self.assertEqual(resp.status_code, 403)

        login_pin = self.client.post(
            "/g/private-pin-test/verify-pin", data={"pin": "4321"}, follow_redirects=False
        )
        self.assertEqual(login_pin.status_code, 303)

        resp_ok = self.client.get(f"/media/preview/{self.private_photo_id}")
        self.assertEqual(resp_ok.status_code, 200)
        self.assertTrue(resp_ok.headers.get("cache-control", "").startswith("private"))

    def test_simulate_pay_blocked_when_disabled(self):
        resp = self.client.post(f"/order/{self.pending_order_code}/simulate-pay")
        self.assertEqual(resp.status_code, 403)
        detail = self.client.get(f"/order/{self.pending_order_code}")
        self.assertEqual(detail.status_code, 200)
        self.assertNotIn("simulate-pay", detail.text)

    def test_checkout_blocked_on_expired_event(self):
        resp = self.client.post(
            "/api/g/expired-event-test/checkout",
            json={
                "photo_ids": [self.expired_photo_id],
                "buyer_name": "Buyer",
                "buyer_whatsapp": "08123456789",
            },
        )
        self.assertEqual(resp.status_code, 400)

    def test_explore_sql_filter_and_xss_escaping(self):
        explore = self.client.get("/explore?q=live")
        self.assertEqual(explore.status_code, 200)
        self.assertIn("Live Public Event", explore.text)
        self.assertNotIn("Expired Public Event", explore.text)

        event_page = self.client.get("/g/live-event-test")
        self.assertEqual(event_page.status_code, 200)
        self.assertNotIn("bad</script>", event_page.text)

    def test_dashboard_revenue_not_capped_at_20(self):
        self.client.cookies.clear()
        login = self.client.post(
            "/login",
            data={"email": "test@fotona.local", "password": "secret123"},
            follow_redirects=False,
        )
        self.assertEqual(login.status_code, 303)
        dashboard = self.client.get("/dashboard")
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn("Rp250.000", dashboard.text)

    def test_csrf_blocks_cross_origin_post(self):
        resp = self.client.post(
            "/logout",
            headers={"Origin": "https://evil.example"},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 403)

    def test_auth_wrong_password_and_register_validation(self):
        self.client.cookies.clear()
        bad_login = self.client.post(
            "/login",
            data={"email": "test@fotona.local", "password": "wrong"},
            follow_redirects=False,
        )
        self.assertEqual(bad_login.status_code, 400)

        short_pw = self.client.post(
            "/register",
            data={
                "full_name": "New User",
                "studio_name": "New Studio",
                "email": "new@fotona.local",
                "password": "123",
            },
            follow_redirects=False,
        )
        self.assertEqual(short_pw.status_code, 400)

    def test_client_selection_quota_and_lock(self):
        self.client.cookies.clear()
        q1, q2, q3 = self.quota_photo_ids

        # Below min (0 < 1)
        r_low = self.client.post("/api/g/quota-test/submit", json={"items": []})
        self.assertEqual(r_low.status_code, 400)

        # Above max (3 > 2)
        r_high = self.client.post(
            "/api/g/quota-test/submit",
            json={"items": [{"photo_id": q1}, {"photo_id": q2}, {"photo_id": q3}]},
        )
        self.assertEqual(r_high.status_code, 400)

        # Valid selection (foreign photo_id ignored, 1 valid kept) -> locks gallery
        r_ok = self.client.post(
            "/api/g/quota-test/submit",
            json={
                "items": [
                    {"photo_id": q1, "note": "Crop dikit"},
                    {"photo_id": self.private_photo_id, "note": "Asing"},
                ]
            },
        )
        self.assertEqual(r_ok.status_code, 200)
        data = r_ok.json()
        self.assertEqual(data["selected_count"], 1)
        self.assertTrue(data["is_locked"])

        # Re-submit rejected because gallery is now locked
        r_locked = self.client.post(
            "/api/g/quota-test/submit",
            json={"items": [{"photo_id": q2}]},
        )
        self.assertEqual(r_locked.status_code, 400)

    def test_download_requires_paid_order(self):
        self.client.cookies.clear()
        r_unpaid = self.client.get(
            f"/order/{self.pending_order_code}/download/{self.public_photo_id}"
        )
        self.assertEqual(r_unpaid.status_code, 403)

        # Photographer marks order paid via dashboard
        login = self.client.post(
            "/login",
            data={"email": "test@fotona.local", "password": "secret123"},
            follow_redirects=False,
        )
        self.assertEqual(login.status_code, 303)
        mark = self.client.post(
            f"/dashboard/orders/{self.pending_order_id}/mark-paid",
            follow_redirects=False,
        )
        self.assertEqual(mark.status_code, 303)

        # Now buyer can download original
        r_paid = self.client.get(
            f"/order/{self.pending_order_code}/download/{self.public_photo_id}"
        )
        self.assertEqual(r_paid.status_code, 200)

    def test_ecosystem_footer_and_qris_wa_confirm(self):
        landing = self.client.get("/")
        self.assertEqual(landing.status_code, 200)
        self.assertIn("https://gellona.web.id", landing.text)
        self.assertIn("https://studio.gellona.web.id", landing.text)
        self.assertIn("https://ngeprint.gellona.web.id", landing.text)

        checkout = self.client.post(
            "/api/g/live-event-test/checkout",
            json={
                "photo_ids": [self.public_photo_id],
                "buyer_name": "QRIS Tester",
                "buyer_whatsapp": "081234567890",
            },
        )
        self.assertEqual(checkout.status_code, 200)
        order_url = checkout.json()["order_url"]

        old_qris, old_wa = amain.QRIS_IMAGE_URL, amain.ADMIN_WHATSAPP
        try:
            amain.QRIS_IMAGE_URL = "https://gellona.web.id/assets/qris.png"
            amain.ADMIN_WHATSAPP = "6281234567890"
            detail = self.client.get(order_url)
            self.assertEqual(detail.status_code, 200)
            self.assertIn("https://gellona.web.id/assets/qris.png", detail.text)
            self.assertIn("https://wa.me/6281234567890", detail.text)
        finally:
            amain.QRIS_IMAGE_URL, amain.ADMIN_WHATSAPP = old_qris, old_wa


if __name__ == "__main__":
    unittest.main()
