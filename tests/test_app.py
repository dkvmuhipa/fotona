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
from app.models import Base, Gallery, Order, Photo, User, utcnow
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
            db.commit()

            cls.private_photo_id = p_priv.id
            cls.expired_photo_id = p_exp.id
            cls.pending_order_code = pending_order.order_code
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


if __name__ == "__main__":
    unittest.main()
