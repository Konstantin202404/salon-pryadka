"""HTTP-сервер салона «Прядка»: запись на услуги + напоминания (SMS/ВК). stdlib + SQLite."""
import argparse
import hmac
import json
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

import service

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/admin": ("admin.html", "text/html; charset=utf-8"),
    "/admin.html": ("admin.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/admin.js": ("admin.js", "text/javascript; charset=utf-8"),
}


def make_server(host="127.0.0.1", port=8797, data_dir=None):
    data_path = Path(data_dir or (ROOT / "runtime"))
    data_path.mkdir(parents=True, exist_ok=True)
    db_path = data_path / "salon.sqlite3"
    outbox = data_path / "outbox"

    setup = service.connect(db_path)
    service.init_db(setup)
    setup.close()

    admin_password = os.environ.get("ADMIN_PASSWORD", "salon-admin")
    sessions = set()
    lock = threading.Lock()
    origin = f"http://127.0.0.1:{port}"
    authority = f"127.0.0.1:{port}"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, status, data, mime="application/json; charset=utf-8", extra_headers=None):
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8") if isinstance(data, (dict, list)) else data
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; frame-ancestors 'none'")
            for k, v in (extra_headers or []):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def cookie_token(self):
            for part in self.headers.get("Cookie", "").split(";"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    if k.strip() == "admin_session":
                        return v.strip()
            return None

        def is_admin(self):
            t = self.cookie_token()
            return bool(t) and t in sessions

        def check_host(self):
            if self.headers.get("Host") != authority:
                self.send(403, {"error": "Откройте точный локальный адрес из терминала."})
                return False
            return True

        def read_json(self):
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 16_384:
                raise ValueError("Неверный размер запроса.")
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                raise ValueError("Ожидается JSON.")
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError("Неверный формат запроса.")
            return body

        def with_db(self, fn):
            con = service.connect(db_path)
            try:
                with lock:
                    return fn(con)
            finally:
                con.close()

        def do_GET(self):
            if not self.check_host():
                return
            parts = urlsplit(self.path)
            path = parts.path
            if path == "/api/health":
                self.send(200, {"ok": True, "mode": "local-training", "version": "salon"})
                return
            if path == "/api/services":
                self.send(200, {"services": [{"id": k, **v} for k, v in service.SERVICES.items()],
                                "masters": service.MASTERS})
                return
            if path == "/api/slots":
                master = (parse_qs(parts.query).get("master") or [None])[0]
                self.send(200, {"slots": self.with_db(lambda c: service.list_slots(c, master))})
                return
            if path == "/api/bookings":
                if not self.is_admin():
                    self.send(401, {"error": "Нужен вход администратора."})
                    return
                self.send(200, {"bookings": self.with_db(service.list_all_bookings)})
                return
            if path == "/api/reminders":
                if not self.is_admin():
                    self.send(401, {"error": "Нужен вход администратора."})
                    return
                self.send(200, {"reminders": self.with_db(service.list_reminders)})
                return
            if path in STATIC:
                fname, mime = STATIC[path]
                file = WEB / fname
                if not file.is_file():
                    self.send(404, {"error": "Страница не найдена."})
                    return
                self.send(200, file.read_bytes(), mime)
                return
            self.send(404, {"error": "Страница не найдена."})

        def do_POST(self):
            if not self.check_host():
                return
            path = urlsplit(self.path).path
            if self.headers.get("Origin") != origin:
                self.send(403, {"error": "Действие разрешено только из локального приложения."})
                return
            try:
                if path == "/api/admin/login":
                    body = self.read_json()
                    pwd = body.get("password", "")
                    if isinstance(pwd, str) and hmac.compare_digest(pwd, admin_password):
                        token = secrets.token_urlsafe(24)
                        sessions.add(token)
                        self.send(200, {"ok": True}, extra_headers=[("Set-Cookie", f"admin_session={token}; HttpOnly; SameSite=Strict; Path=/")])
                    else:
                        self.send(401, {"error": "Неверный пароль администратора."})
                    return
                if path == "/api/admin/logout":
                    t = self.cookie_token()
                    sessions.discard(t)
                    self.send(200, {"ok": True}, extra_headers=[("Set-Cookie", "admin_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0")])
                    return
                if path == "/api/bookings":
                    b = self.read_json()
                    bid = self.with_db(lambda c: service.book(c, b.get("slot_id"), b.get("service_id"), b.get("name"), b.get("contact"), b.get("channel")))
                    slots = self.with_db(service.list_slots)
                    slot = next((s for s in slots if s["id"] == b.get("slot_id")), None)
                    self.send(201, {"booking_id": bid, "slot": slot})
                    return
                if path.startswith("/api/bookings/") and path.endswith("/cancel"):
                    if not self.is_admin():
                        self.send(401, {"error": "Нужен вход администратора."})
                        return
                    bid = int(path.split("/")[3])
                    self.with_db(lambda c: service.cancel_booking(c, bid))
                    self.send(200, {"ok": True})
                    return
                if path == "/api/reminders/dispatch":
                    if not self.is_admin():
                        self.send(401, {"error": "Нужен вход администратора."})
                        return
                    res = self.with_db(lambda c: service.dispatch_reminders(c, str(outbox)))
                    self.send(200, res)
                    return
                self.send(404, {"error": "Действие не найдено."})
            except service.SlotFull as e:
                self.send(409, {"error": str(e)})
            except service.ValidationError as e:
                payload = {"error": str(e)}
                if e.field:
                    payload["field"] = e.field
                self.send(400, payload)
            except service.NotFound as e:
                self.send(404, {"error": str(e)})
            except (ValueError, json.JSONDecodeError):
                self.send(400, {"error": "Проверьте данные формы."})
            except OSError:
                self.send(500, {"error": "Не удалось сохранить. Проверьте папку runtime."})

    return ThreadingHTTPServer((host, port), Handler)


def main():
    p = argparse.ArgumentParser(description="Салон «Прядка»: запись + напоминания")
    p.add_argument("--port", type=int, default=8797)
    p.add_argument("--data-dir", type=Path)
    a = p.parse_args()
    if not 1024 <= a.port <= 65535:
        p.error("Порт 1024–65535.")
    try:
        srv = make_server("127.0.0.1", a.port, a.data_dir)
    except OSError:
        p.error("Порт занят. Запустите с --port 8798.")
    print(f"Салон: http://127.0.0.1:{a.port}   Админка: /admin", flush=True)
    print("Пароль админки: ADMIN_PASSWORD (по умолчанию salon-admin). Напоминания — SMS/ВК; по умолчанию учебный outbox.", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
