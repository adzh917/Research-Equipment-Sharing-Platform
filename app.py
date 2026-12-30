
import argparse
import hashlib
import json
import logging
import mimetypes
import re
import secrets
import time
import webbrowser
from decimal import Decimal
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pymysql

from bookings import Bookings
from assistant_service import Assistant
from db import ROOT, Database, connection, install, password_matches, stamp
from management import Management
from services import Catalog, Problem, role

SITE = ROOT / "site"
COOKIE = "research_session"
SESSION_SECONDS = 12 * 60 * 60
PUBLIC_ACCOUNT = """SELECT a.id,a.username,a.name,a.role,a.unit_id,u.name AS unit
                    FROM accounts a LEFT JOIN units u ON u.id=a.unit_id"""


def fingerprint(token):
    return hashlib.sha256(token.encode()).hexdigest()


def json_value(value):
    if isinstance(value, Decimal):
        return float(value)
    raise TypeError(type(value).__name__)


class Application(BaseHTTPRequestHandler):
    def do_GET(self):
        self.serve()

    def do_POST(self):
        self.serve()

    def reply(self, content, mime, status=200, cookie=None):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
                         "form-action 'self'; style-src 'self' 'unsafe-inline'")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(content)

    def json(self, data, status=200):
        output = json.dumps(data, ensure_ascii=False, default=json_value).encode()
        self.reply(output, "application/json; charset=utf-8", status, self.new_cookie)

    def read_json(self):
        origin = self.headers.get("Origin")
        if origin and urlsplit(origin).netloc.lower() != self.headers.get("Host", "").lower():
            raise Problem("请求来源无效", 403)
        if self.headers.get_content_type() != "application/json":
            raise Problem("请求须使用 JSON 格式", 415)
        try:
            size = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            raise Problem("请求长度无效") from None
        if not 0 < size <= 65_536:
            raise Problem("请求过大或为空", 413)
        try:
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError
            return data
        except (UnicodeError, ValueError):
            raise Problem("JSON 格式有误") from None

    def token(self):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except CookieError:
            return None
        return cookie[COOKIE].value if COOKIE in cookie else None

    def auth(self, db, token):
        if not token:
            return None
        return db.one(
            PUBLIC_ACCOUNT + """
            JOIN sessions s ON s.account_id=a.id
            WHERE s.id=%s AND s.expires>%s AND a.active=1""",
            fingerprint(token), int(time.time())
        )

    def session_cookie(self, value, max_age):
        secure = "; Secure" if self.server.secure_cookies else ""
        return f"{COOKIE}={value}; HttpOnly; SameSite=Lax; Path=/; Max-Age={max_age}{secure}"

    def login(self, db, data):
        username, password = data.get("username"), data.get("password")
        if not isinstance(username, str) or not isinstance(password, str) or len(username) > 40 or len(password) > 128:
            raise Problem("账号或密码错误", 401)
        row = db.one("SELECT id,password,active FROM accounts WHERE username=%s FOR UPDATE", username.strip())
        if not row or not password_matches(password, row["password"]) or not row["active"]:
            raise Problem("账号或密码错误，或账号已停用", 401)
        old_token = self.token()
        if old_token:
            db.write("DELETE FROM sessions WHERE id=%s", fingerprint(old_token))
        token = secrets.token_urlsafe(32)
        db.write("DELETE FROM sessions WHERE expires<=%s", int(time.time()))
        db.write("INSERT INTO sessions(id,account_id,expires) VALUES(%s,%s,%s)",
                 fingerprint(token), row["id"], int(time.time()) + SESSION_SECONDS)
        self.new_cookie = self.session_cookie(token, SESSION_SECONDS)
        return db.one(PUBLIC_ACCOUNT + " WHERE a.id=%s", row["id"])

    def api(self, db, path, query, method, data):
        token = self.token()
        account = self.auth(db, token)
        catalog, bookings, management = Catalog(db), Bookings(db), Management(db)
        if method == "GET":
            routes = {
                "/api/me": lambda: {"account": account, "now": stamp(), "demo": self.server.demo},
                "/api/meta": lambda: {
                    "categories": db.all("SELECT * FROM categories ORDER BY id"),
                    "units": db.all("SELECT * FROM units ORDER BY name"),
                    "summary": db.one(
                        """SELECT COUNT(*) AS devices,COUNT(DISTINCT unit_id) AS units,
                                  COUNT(DISTINCT city) AS cities FROM published_equipment"""
                    ),
                },
                "/api/equipment": lambda: catalog.search(query),
                "/api/bookings": lambda: bookings.list(account, query),
                "/api/submissions": lambda: catalog.submissions(account, query),
                "/api/labs": lambda: management.labs(account),
                "/api/accounts": lambda: management.accounts(account, query),
                "/api/announcements": management.announcements,
                "/api/suggestions": lambda: management.suggestions(account),
                "/api/stats": lambda: management.stats(account, query),
            }
            if path in routes:
                return routes[path]()
            match = re.fullmatch(r"/api/(equipment|bookings)/([0-9]{1,10})/(maintenance|events)", path)
            if match and (match[1], match[3]) in {("equipment", "maintenance"), ("bookings", "events")}:
                handler = bookings.maintenance if match[1] == "equipment" else bookings.history
                return handler(account, int(match[2]))
            match = re.fullmatch(r"/api/equipment/([0-9]{1,10})", path)
            if match:
                return catalog.detail(int(match[1]), query.get("date"))
        elif method == "POST":
            if path == "/api/assistant":
                role(account, "user", "unit", "admin")
                return Assistant(db, catalog).run(account, data)
            if path == "/api/login":
                return self.login(db, data)
            if path == "/api/register":
                return management.add_account(account, data, registration=True)
            role(account, "user", "unit", "admin")
            if path == "/api/logout":
                db.write("DELETE FROM sessions WHERE id=%s", fingerprint(token))
                self.new_cookie = self.session_cookie("", 0)
                return {}
            routes = {
                "/api/submissions": catalog.submit,
                "/api/labs": management.add_lab,
                "/api/accounts": management.add_account,
                "/api/units": management.add_unit,
                "/api/announcements": management.publish,
                "/api/suggestions": management.suggest,
            }
            if path in routes:
                return routes[path](account, data)
            handlers = {
                ("equipment", "book"): bookings.create,
                ("equipment", "maintenance"): bookings.add_maintenance,
                ("maintenance", "cancel"): bookings.cancel_maintenance,
                ("bookings", "status"): bookings.update,
                ("bookings", "review"): bookings.review,
                ("submissions", "decision"): catalog.decide,
                ("accounts", "update"): management.update_account,
                ("suggestions", "respond"): management.respond,
            }
            match = re.fullmatch(r"/api/([a-z]+)/([0-9]{1,10})/([a-z]+)", path)
            if match and (handler := handlers.get((match[1], match[3]))):
                return handler(account, int(match[2]), data)
        raise Problem("页面或操作不存在", 404)

    def serve(self):
        self.new_cookie = None
        url = urlsplit(self.path)
        if not url.path.startswith("/api/"):
            return self.static(url.path)
        try:
            query = {key: values[0] for key, values in parse_qs(url.query, max_num_fields=32).items()}
            data = self.read_json() if self.command == "POST" else None
            with connection() as conn:
                result = self.api(Database(conn), url.path, query, self.command, data)
                conn.commit()
            self.json(result)
        except Problem as exc:
            self.json({"error": str(exc)}, exc.status)
        except ValueError:
            self.json({"error": "请求参数无效"}, 400)
        except pymysql.IntegrityError as exc:
            if exc.args[0] == 1062:
                self.json({"error": "编号、名称或账号已存在，或该操作已完成"}, 409)
            else:
                logging.exception("Database integrity error")
                self.json({"error": "数据不符合保存条件"}, 400)
        except pymysql.OperationalError:
            logging.exception("Database operation failed")
            self.json({"error": "数据库暂时不可用，请稍后重试"}, 503)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            logging.exception("Unexpected request error")
            self.json({"error": "请求处理失败"}, 500)

    def static(self, path):
        if path == "/":
            path = "/index.html"
        if self.command != "GET" or not re.fullmatch(r"/(?:index\.html|app\.js|styles\.css|images/[a-z-]+\.jpg)", path):
            self.send_error(404)
            return
        file = SITE / path[1:]
        if not file.is_file():
            self.send_error(404)
            return
        mime = mimetypes.guess_type(file)[0] or "application/octet-stream"
        if mime.startswith("text/"):
            mime += "; charset=utf-8"
        self.reply(file.read_bytes(), mime)


def run(host, port, *, demo=False, secure=False, open_browser=False):
    with ThreadingHTTPServer((host, port), Application) as server:
        server.demo = demo
        server.secure_cookies = secure
        url = f"http://{host}:{port}"
        print(f"科研设备共享平台 {url}", flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--init", action="store_true", help="初始化或更新数据库结构")
    parser.add_argument("--demo", action="store_true", help="在界面上显示演示账号入口")
    parser.add_argument("--secure-cookies", action="store_true", help="HTTPS 反向代理部署时启用")
    options = parser.parse_args()
    if options.init:
        install()
    else:
        with connection() as conn:
            Database(conn).one("SELECT id FROM accounts LIMIT 1")
    run(options.host, options.port, demo=options.demo, secure=options.secure_cookies)


if __name__ == "__main__":
    main()
