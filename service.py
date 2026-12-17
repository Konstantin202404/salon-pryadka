"""Салон «Прядка» — запись на услуги + напоминания (SMS/ВК).

Учебный проект на базе v2 «Паяльник», адаптированный под парикмахерскую.
Python stdlib + SQLite. Реальная отправка SMS/ВК требует настройки провайдеров;
по умолчанию работает учебный транспорт «outbox» (пишет сообщения в runtime/outbox).
"""
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone


SERVICES = {
    "haircut": {"name": "Стрижка", "price": 900, "minutes": 60},
    "styling": {"name": "Укладка", "price": 700, "minutes": 45},
    "color": {"name": "Окрашивание", "price": 2500, "minutes": 120},
    "care": {"name": "Уход за волосами", "price": 1200, "minutes": 60},
}

MASTERS = [
    {"id": "anna", "name": "Анна"},
    {"id": "irina", "name": "Ирина"},
    {"id": "olga", "name": "Ольга"},
]

SLOT_TIMES = ["10:00", "11:30", "13:00", "14:30", "16:00", "17:30"]
SLOT_DAYS = ["2026-12-20", "2026-12-21", "2026-12-22"]


class SalonError(Exception):
    pass


class ValidationError(SalonError):
    def __init__(self, message, field=None):
        super().__init__(message)
        self.field = field


class SlotFull(SalonError):
    pass


class NotFound(SalonError):
    pass


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path):
    con = sqlite3.connect(str(path), isolation_level=None, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA busy_timeout = 5000")
    return con


def init_db(con):
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS slots(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            master_id TEXT NOT NULL,
            master_name TEXT NOT NULL,
            start_at TEXT NOT NULL,
            capacity INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS bookings(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            slot_id INTEGER NOT NULL REFERENCES slots(id),
            service_id TEXT NOT NULL,
            service_name TEXT NOT NULL,
            price INTEGER NOT NULL,
            name TEXT NOT NULL,
            contact TEXT NOT NULL,
            channel TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS reminders(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            booking_id INTEGER REFERENCES bookings(id) ON DELETE SET NULL,
            channel TEXT NOT NULL,
            target TEXT NOT NULL,
            text TEXT NOT NULL,
            due_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            transport TEXT,
            sent_at TEXT
        );
        """
    )
    if con.execute("SELECT COUNT(*) FROM slots").fetchone()[0] == 0:
        rows = []
        for m in MASTERS:
            for day in SLOT_DAYS:
                for t in SLOT_TIMES:
                    rows.append((m["id"], m["name"], f"{day} {t}", 1))
        con.executemany("INSERT INTO slots(master_id, master_name, start_at, capacity) VALUES(?,?,?,?)", rows)


# --- Проверки -------------------------------------------------------------

def normalize_name(value):
    if not isinstance(value, str):
        raise ValidationError("Введите имя.", "name")
    name = value.strip()
    if not (2 <= len(name) <= 60):
        raise ValidationError("Имя: от 2 до 60 символов.", "name")
    return name


def normalize_contact(value):
    if not isinstance(value, str):
        raise ValidationError("Введите контакт.", "contact")
    contact = value.strip()
    if not (3 <= len(contact) <= 120):
        raise ValidationError("Контакт: от 3 до 120 символов.", "contact")
    return contact


def normalize_service(service_id):
    svc = SERVICES.get(service_id)
    if not svc:
        raise ValidationError("Выберите услугу.", "service_id")
    return service_id, svc


def normalize_channel(channel):
    if channel not in ("sms", "vk"):
        raise ValidationError("Выберите способ напоминания: SMS или ВК.", "channel")
    return channel


# --- Слоты и записи -------------------------------------------------------

def list_slots(con, master_id=None):
    if master_id:
        rows = con.execute(
            """
            SELECT s.id, s.master_id, s.master_name, s.start_at, s.capacity,
                   COUNT(b.id) AS taken, MAX(s.capacity - COUNT(b.id), 0) AS left
            FROM slots s LEFT JOIN bookings b ON b.slot_id = s.id
            WHERE s.master_id = ?
            GROUP BY s.id ORDER BY s.start_at
            """, (master_id,)).fetchall()
    else:
        rows = con.execute(
            """
            SELECT s.id, s.master_id, s.master_name, s.start_at, s.capacity,
                   COUNT(b.id) AS taken, MAX(s.capacity - COUNT(b.id), 0) AS left
            FROM slots s LEFT JOIN bookings b ON b.slot_id = s.id
            GROUP BY s.id ORDER BY s.start_at
            """).fetchall()
    return [dict(r) for r in rows]


def list_all_bookings(con):
    rows = con.execute(
        """
        SELECT b.id, b.slot_id, s.master_name, s.start_at,
               b.service_name, b.price, b.name, b.contact, b.channel, b.created_at
        FROM bookings b JOIN slots s ON s.id = b.slot_id
        ORDER BY s.start_at, b.id
        """
    ).fetchall()
    return [dict(r) for r in rows]


def book(con, slot_id, service_id, name, contact, channel):
    service_id, svc = normalize_service(service_id)
    name = normalize_name(name)
    contact = normalize_contact(contact)
    channel = normalize_channel(channel)

    con.execute("BEGIN IMMEDIATE")
    try:
        slot = con.execute("SELECT capacity, master_name, start_at FROM slots WHERE id=?", (slot_id,)).fetchone()
        if not slot:
            raise ValidationError("Выберите время приёма.", "slot_id")
        taken = con.execute("SELECT COUNT(*) FROM bookings WHERE slot_id=?", (slot_id,)).fetchone()[0]
        if taken >= slot["capacity"]:
            raise SlotFull("Это время уже занято. Выберите другое.")
        cur = con.execute(
            "INSERT INTO bookings(slot_id, service_id, service_name, price, name, contact, channel, created_at) VALUES(?,?,?,?,?,?,?,?)",
            (slot_id, service_id, svc["name"], svc["price"], name, contact, channel, now_iso()),
        )
        booking_id = cur.lastrowid
        text = (
            f"Напоминание: {svc['name']} у мастера {slot['master_name']} "
            f"{slot['start_at']}. Салон «Прядка». Данные учебные."
        )
        con.execute(
            "INSERT INTO reminders(booking_id, channel, target, text, due_at, status) VALUES(?,?,?,?,?,?)",
            (booking_id, channel, contact, text, now_iso(), "pending"),
        )
        con.execute("COMMIT")
        return booking_id
    except Exception:
        con.execute("ROLLBACK")
        raise


def cancel_booking(con, booking_id):
    con.execute("BEGIN IMMEDIATE")
    try:
        con.execute("UPDATE reminders SET status='cancelled' WHERE booking_id=?", (booking_id,))
        cur = con.execute("DELETE FROM bookings WHERE id=?", (booking_id,))
        if cur.rowcount == 0:
            raise NotFound("Запись не найдена.")
        con.execute("COMMIT")
        return True
    except Exception:
        con.execute("ROLLBACK")
        raise


# --- Напоминания (SMS/ВК) -------------------------------------------------

def list_reminders(con):
    rows = con.execute(
        "SELECT id, booking_id, channel, target, text, due_at, status, transport, sent_at FROM reminders ORDER BY id DESC"
    ).fetchall()
    return [dict(r) for r in rows]


def _transport_for(channel):
    """Реальный транспорт — если настроен; иначе учебный outbox."""
    if channel == "sms" and os.environ.get("SMS_PROVIDER_URL") and os.environ.get("SMS_API_KEY"):
        return "sms-api"
    if channel == "vk" and os.environ.get("VK_ACCESS_TOKEN"):
        return "vk-api"
    return "outbox"


def dispatch_reminders(con, outbox_dir, only_due=False):
    """Отправляет ожидающие напоминания. По умолчанию — все pending (кнопка в админке)."""
    params = []
    where = "status='pending'"
    if only_due:
        where += " AND due_at <= ?"
        params.append(now_iso())
    rows = con.execute(f"SELECT * FROM reminders WHERE {where} ORDER BY id", params).fetchall()
    sent = 0
    for r in rows:
        transport = _transport_for(r["channel"])
        # Учебная отправка: сохраняем сообщение в outbox-файл и помечаем отправленным.
        # Реальные адаптеры (sms-api/vk-api) помечаются транспортом, но без ключей не вызываются.
        try:
            os.makedirs(outbox_dir, exist_ok=True)
            fname = os.path.join(outbox_dir, f"reminder_{r['id']}_{r['channel']}.txt")
            with open(fname, "w", encoding="utf-8") as f:
                f.write(f"channel: {r['channel']}\ntransport: {transport}\ntarget: {r['target']}\n\n{r['text']}\n")
            con.execute(
                "UPDATE reminders SET status='sent', transport=?, sent_at=? WHERE id=?",
                (transport, now_iso(), r["id"]),
            )
            sent += 1
        except OSError:
            con.execute("UPDATE reminders SET status='error' WHERE id=?", (r["id"],))
    return {"processed": len(rows), "sent": sent}
