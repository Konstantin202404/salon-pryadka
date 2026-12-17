import tempfile
import threading
import unittest
from pathlib import Path

import service


def fresh(path):
    con = service.connect(path)
    service.init_db(con)
    return con


class SalonTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.db = self.dir / "salon.sqlite3"
        self.con = fresh(self.db)

    def tearDown(self):
        self.con.close()
        self.tmp.cleanup()

    def _first_free_slot(self):
        return next(s for s in service.list_slots(self.con) if s["left"] > 0)

    def test_seed_slots(self):
        slots = service.list_slots(self.con)
        self.assertEqual(len(slots), len(service.MASTERS) * len(service.SLOT_TIMES) * len(service.SLOT_DAYS))
        for s in slots:
            self.assertEqual(s["capacity"], 1)
            self.assertEqual(s["left"], 1)

    def test_book_creates_booking_and_reminder(self):
        slot = self._first_free_slot()
        bid = service.book(self.con, slot["id"], "haircut", "Анна", "+79991234567", "sms")
        self.assertIsInstance(bid, int)
        bookings = service.list_all_bookings(self.con)
        self.assertEqual(bookings[0]["service_name"], "Стрижка")
        self.assertEqual(bookings[0]["price"], 900)
        rem = service.list_reminders(self.con)
        self.assertEqual(len(rem), 1)
        self.assertEqual(rem[0]["booking_id"], bid)
        self.assertEqual(rem[0]["channel"], "sms")
        self.assertEqual(rem[0]["status"], "pending")
        self.assertIn("Стрижка", rem[0]["text"])

    def test_slot_capacity_one(self):
        slot = self._first_free_slot()
        service.book(self.con, slot["id"], "styling", "Ирина", "vk.com/irina", "vk")
        with self.assertRaises(service.SlotFull):
            service.book(self.con, slot["id"], "color", "Ольга", "+79990000000", "sms")

    def test_validation(self):
        slot = self._first_free_slot()["id"]
        for kw, field in [
            (dict(service_id="nope", name="Анна", contact="12345", channel="sms"), "service_id"),
            (dict(service_id="haircut", name="Я", contact="12345", channel="sms"), "name"),
            (dict(service_id="haircut", name="Анна", contact="", channel="sms"), "contact"),
            (dict(service_id="haircut", name="Анна", contact="12345", channel="fax"), "channel"),
        ]:
            with self.assertRaises(service.ValidationError) as ctx:
                service.book(self.con, slot, kw["service_id"], kw["name"], kw["contact"], kw["channel"])
            self.assertEqual(ctx.exception.field, field)

    def test_cancel_marks_reminder(self):
        slot = self._first_free_slot()
        bid = service.book(self.con, slot["id"], "care", "Мария", "vk.com/maria", "vk")
        service.cancel_booking(self.con, bid)
        self.assertEqual(len(service.list_all_bookings(self.con)), 0)
        rem = service.list_reminders(self.con)
        self.assertEqual(rem[0]["status"], "cancelled")
        with self.assertRaises(service.NotFound):
            service.cancel_booking(self.con, 999999)

    def test_dispatch_reminders_outbox(self):
        slot = self._first_free_slot()
        service.book(self.con, slot["id"], "haircut", "Анна", "+79991234567", "sms")
        outbox = self.dir / "outbox"
        res = service.dispatch_reminders(self.con, str(outbox))
        self.assertEqual(res["processed"], 1)
        self.assertEqual(res["sent"], 1)
        rem = service.list_reminders(self.con)[0]
        self.assertEqual(rem["status"], "sent")
        self.assertEqual(rem["transport"], "outbox")
        files = list(outbox.glob("reminder_*.txt"))
        self.assertEqual(len(files), 1)
        content = files[0].read_text(encoding="utf-8")
        self.assertIn("Стрижка", content)
        self.assertIn("+79991234567", content)

    def test_persistence_after_reconnect(self):
        slot = self._first_free_slot()
        service.book(self.con, slot["id"], "haircut", "Анна", "+79991234567", "sms")
        self.con.close()
        self.con = fresh(self.db)
        self.assertEqual(len(service.list_all_bookings(self.con)), 1)
        self.assertEqual(len(service.list_reminders(self.con)), 1)

    def test_concurrent_slot(self):
        slot = self._first_free_slot()
        results = []
        barrier = threading.Barrier(2)

        def worker(name):
            c = service.connect(self.db)
            try:
                barrier.wait()
                service.book(c, slot["id"], "haircut", name, "12345", "sms")
                results.append("ok")
            except service.SlotFull:
                results.append("full")
            finally:
                c.close()

        ts = [threading.Thread(target=worker, args=("Анна",)), threading.Thread(target=worker, args=("Ирина",))]
        for t in ts: t.start()
        for t in ts: t.join()
        self.assertEqual(results.count("ok"), 1)
        self.assertEqual(len(service.list_all_bookings(self.con)), 1)


if __name__ == "__main__":
    unittest.main()
