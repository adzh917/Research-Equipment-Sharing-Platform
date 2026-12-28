
"""Integration checks against a running, disposable demo MySQL instance."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from http.cookiejar import CookieJar
import json
from pathlib import Path
import re
import sys
import time
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from db import Database, clock, connection, stamp

BASE = ""
DATA = Path()
PASSWORD = "Demo2026!"


class Client:
    def __init__(self, user=None, password=PASSWORD):
        self.opener = build_opener(HTTPCookieProcessor(CookieJar()))
        if user:
            self.call("/login", {"username": user, "password": password})

    def call(self, path, body=None, status=200):
        request = Request(BASE + "/api" + path)
        if body is not None:
            request.data = json.dumps(body).encode("utf-8")
            request.add_header("Content-Type", "application/json")
        try:
            response = self.opener.open(request, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            content = json.load(response)
            if response.status != status:
                raise AssertionError(f"{path} expected {status}, got {response.status} {content}")
            return content


class PlatformTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.public = Client()
        cls.admin = Client("admin")
        cls.unit = Client("lab")
        cls.other_unit = Client("lab2")
        cls.user = Client("researcher")
        cls.mark = str(time.time_ns())[-9:]

    def create_user(self, prefix):
        name = prefix + self.mark
        record = self.public.call("/register", {"username": name, "password": PASSWORD, "name": "验收用户"})
        return Client(name), record["id"], name

    def demo_database(self):
        log = (DATA / "mysql.log").read_text(encoding="utf-8", errors="replace")
        port = int(re.findall(r"port: (\d+)  MySQL Community", log)[-1])
        secret = json.loads((DATA / "mysql-credentials.json").read_text(encoding="utf-8"))["app"]
        return connection(port=port, user="research_app", database="research_share", password=secret)

    def test_01_catalog_search_location_and_calendar(self):
        devices = self.public.call("/equipment")
        self.assertGreaterEqual(len(devices), 6)
        device = next(row for row in devices if row["code"] == "SM-001")
        params = urlencode({"q": "扫描 ZEISS", "category": device["category_id"],
                            "unit": device["unit_id"], "city": device["city"]})
        self.assertEqual([row["code"] for row in self.public.call("/equipment?" + params)], ["SM-001"])
        self.assertEqual(self.public.call("/equipment?q=%25%5F"), [])
        detail = self.public.call("/equipment/" + str(device["equipment_id"]))
        self.assertEqual(len(detail["schedule"]), 7)
        self.assertTrue(detail["address"] and detail["latitude"] and detail["longitude"])
        self.assertTrue(detail["service"] and detail["reviews"])
        now = clock().date()
        next_monday = now + timedelta(days=7 - now.weekday())
        weekend = next_monday + timedelta(days=5)
        filters = urlencode({"q": "SM-001", "date": next_monday.isoformat()})
        self.assertEqual(len(self.public.call("/equipment?" + filters)), 1)
        filters = urlencode({"q": "SM-001", "date": weekend.isoformat()})
        self.assertEqual(self.public.call("/equipment?" + filters), [])

    def test_02_submission_approval_and_version_history(self):
        lab = self.unit.call("/labs", {"name": "器材验收实验室" + self.mark})["id"]
        values = {
            "code": "QA-" + self.mark, "lab_id": lab, "name": "验收共享仪器" + self.mark,
            "category_id": 2, "model": "Test 2026", "address": "实验楼 2 层",
            "latitude": "39.14", "longitude": "117.25", "description": "用于校准。",
            "service": "预约后现场测试。", "contact": "实验室值班人员",
            "weekdays": 31, "opens": "09:00", "closes": "17:00"
        }
        new = self.unit.call("/submissions", values)
        item = new["equipment_id"]
        self.public.call(f"/equipment/{item}", status=404)
        self.other_unit.call("/submissions", values, status=404)
        self.unit.call(f"/submissions/{new['id']}/decision", {"decision": "published"}, status=403)
        self.admin.call(f"/submissions/{new['id']}/decision", {"decision": "rejected"}, status=400)
        self.admin.call(f"/submissions/{new['id']}/decision", {"decision": "rejected", "reason": "补充信息"})
        self.public.call(f"/equipment/{item}", status=404)
        resubmit = self.unit.call("/submissions", values | {"equipment_id": item})
        self.admin.call(f"/submissions/{resubmit['id']}/decision", {"decision": "published"})
        self.assertEqual(self.public.call(f"/equipment/{item}")["model"], "Test 2026")
        change = self.unit.call("/submissions", values | {"equipment_id": item, "model": "Test 2027"})
        self.assertEqual(self.public.call(f"/equipment/{item}")["model"], "Test 2026")
        self.admin.call(f"/submissions/{change['id']}/decision", {"decision": "published"})
        self.assertEqual(self.public.call(f"/equipment/{item}")["model"], "Test 2027")
        versions = [row["status"] for row in self.unit.call("/submissions") if row["equipment_id"] == item]
        self.assertEqual(versions, ["published", "superseded", "rejected"])

    def test_03_concurrent_booking_completion_and_review(self):
        device = next(row for row in self.public.call("/equipment") if row["code"] == "SM-001")
        path = f"/equipment/{device['equipment_id']}/book"
        first, _, _ = self.create_user("first")
        second, _, _ = self.create_user("second")
        day = clock()
        day += timedelta(days=7 - day.weekday())
        values = {"starts": f"{day.date()}T10:00", "ends": f"{day.date()}T11:00", "purpose": "并发验收"}
        one = first.call(path, values)["id"]
        two = second.call(path, values)["id"]
        first.call(path, values, status=409)
        self.other_unit.call(f"/bookings/{one}/status", {"action": "approve"}, status=403)
        second.call(f"/bookings/{one}/status", {"action": "cancel"}, status=403)
        first.call(f"/bookings/{one}/review", {"rating": 5, "comment": "提前评价"}, status=409)
        sessions = (self.unit, Client("lab"))

        def approve(args):
            session, item = args
            try:
                session.call(f"/bookings/{item}/status", {"action": "approve"})
                return item
            except AssertionError as failure:
                if "got 409" not in str(failure):
                    raise
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            winners = list(filter(None, pool.map(approve, zip(sessions, [one,two]))))
        self.assertEqual(len(winners), 1)
        winner = winners[0]
        loser = one if winner == two else two
        reviewer = first if winner == one else second
        self.unit.call(f"/bookings/{loser}/status", {"action": "reject"}, status=400)
        self.unit.call(f"/bookings/{loser}/status", {"action": "reject", "reason": "预约时段已被占用"})
        self.unit.call(f"/bookings/{winner}/status", {"action": "complete"}, status=409)
        detail = self.public.call(f"/equipment/{device['equipment_id']}?date={day.date()}")
        self.assertEqual(detail["schedule"][0]["reserved"][0]["starts"], values["starts"])
        self.assertEqual(detail["schedule"][0]["free"], [{"start": "09:00", "end": "10:00"}, {"start": "11:00", "end": "17:00"}])

        # Advance the test order into the past so that the real completion endpoint can be exercised.
        with self.demo_database() as conn:
            db = Database(conn)
            db.write("UPDATE bookings SET starts=%s,ends=%s WHERE id=%s", stamp(clock() - timedelta(hours=2)),
                     stamp(clock() - timedelta(hours=1)), winner)
            conn.commit()
        self.unit.call(f"/bookings/{winner}/status", {"action": "complete"})
        reviewer.call(f"/bookings/{winner}/review", {"rating": 5, "comment": "验收完成 " + self.mark})
        reviewer.call(f"/bookings/{winner}/review", {"rating": 5, "comment": "重复评价"}, status=409)
        self.assertTrue(any(self.mark in r["comment"] for r in self.public.call(f"/equipment/{device['equipment_id']}")["reviews"]))
        viewer = [row for row in reviewer.call("/bookings") if row["id"] == winner][0]
        self.assertEqual([event["status"] for event in viewer["events"]], ["pending","approved","completed"])

    def test_04_accounts_and_unit_creation(self):
        account, account_id, username = self.create_user("inactive")
        self.admin.call(f"/accounts/{account_id}/update", {"name": "已停用用户", "active": "0"})
        self.assertIsNone(account.call("/me")["account"])
        self.public.call("/login", {"username": username, "password": PASSWORD}, status=401)
        self.admin.call(f"/accounts/{account_id}/update", {"name": "已启用用户", "active": "1", "password": "Changed2026!"})
        Client(username,"Changed2026!")
        item = self.admin.call("/units", {"name": "验收单位" + self.mark, "city": "天津"})
        self.admin.call("/accounts", {"name":"验收管理员","username":"unit" + self.mark,"password":PASSWORD,
                                      "role":"unit","unit_id":item["id"]})
        new_unit = Client("unit" + self.mark)
        self.assertEqual(new_unit.call("/labs"), [])
        self.assertGreaterEqual(self.admin.call("/stats")["summary"]["units"], 4)
        self.user.call("/accounts", status=403)

    def test_05_announcements_and_suggestion_delivery(self):
        notice = {"source":"national","title":"国家平台动态验收 " + self.mark,"body":"公告正文"}
        self.user.call("/announcements",notice,status=403)
        record = self.admin.call("/announcements",notice)
        self.assertTrue(any(row["id"] == record["id"] for row in self.public.call("/announcements")))
        feedback = self.user.call("/suggestions",{"destination":"national","subject":"验收建议","body":self.mark})["id"]
        self.assertFalse(any(row["id"] == feedback for row in self.unit.call("/suggestions")))
        self.admin.call(f"/suggestions/{feedback}/respond",{"action":"reply","reply":"已核实，已提交转报。"})
        self.admin.call(f"/suggestions/{feedback}/respond",{"action":"forward","note":"验收登记凭证"})
        entry = next(row for row in self.user.call("/suggestions") if row["id"] == feedback)
        self.assertTrue(entry["reply"] and entry["forwarded_at"])

    def test_06_maintenance_blocks_booking_and_availability(self):
        equip = self.public.call("/equipment?q=SM-001")[0]["equipment_id"]
        day = clock().date()
        day += timedelta(days=14 - day.weekday())
        order_path = f"/equipment/{equip}/book"
        maintenance_path = f"/equipment/{equip}/maintenance"
        values = {"starts":f"{day}T10:00", "ends":f"{day}T11:00", "purpose":"设备维护验收"}
        booking = self.user.call(order_path, values)["id"]
        self.unit.call(f"/bookings/{booking}/status", {"action":"approve"})
        block = {"starts": f"{day}T09:00", "ends": f"{day + timedelta(days=1)}T17:00", "reason":"校准"}
        preview = self.unit.call(maintenance_path, block)
        self.assertEqual([row["id"] for row in preview["affected"]], [booking])
        self.other_unit.call(maintenance_path, block, status=403)
        self.assertEqual(self.unit.call(maintenance_path), [])
        result = self.unit.call(maintenance_path, block | {"confirmed_ids":[booking]})
        self.assertEqual(result["cancelled_count"], 1)
        self.user.call(order_path, values, status=409)
        chart = self.public.call(f"/equipment/{equip}?date={day}")["schedule"]
        self.assertEqual([item["free"] for item in chart[:2]], [[], []])
        self.assertEqual(self.public.call(f"/equipment?q=SM-001&date={day}&page=1")["total"], 0)
        history = self.user.call(f"/bookings/{booking}/events")
        self.assertEqual(history[-1]["status"], "cancelled")
        self.assertIn("校准", history[-1]["note"])
        self.unit.call(f"/maintenance/{result['id']}/cancel", {})
        self.assertEqual(self.public.call(f"/equipment?q=SM-001&date={day}&page=1")["total"], 1)

    def test_07_pagination_and_expired_booking_history(self):
        equip = self.public.call("/equipment?q=SM-001")[0]["equipment_id"]
        first = self.public.call("/equipment?page=1&size=2")
        second = self.public.call("/equipment?page=2&size=2")
        self.assertEqual(first["total"], second["total"])
        self.assertEqual(len(first["items"]), 2)
        self.assertLess(first["items"][-1]["equipment_id"], second["items"][0]["equipment_id"])
        day = clock().date()
        day += timedelta(days=21 - day.weekday())
        booking = self.user.call(f"/equipment/{equip}/book",
            {"starts":f"{day}T10:00", "ends":f"{day}T11:00", "purpose":"过期订单验收"})["id"]
        with self.demo_database() as conn:
            Database(conn).write("UPDATE bookings SET starts=%s,ends=%s WHERE id=%s",
                stamp(clock() - timedelta(hours=2)), stamp(clock() - timedelta(hours=1)), booking)
            conn.commit()
        page = self.user.call("/bookings?status=expired&page=1&size=1")
        self.assertEqual(page["items"][0]["id"], booking)
        self.assertEqual(page["items"][0]["status"], "expired")
        self.assertNotIn("events", page["items"][0])
        self.assertFalse(any(row["id"] == booking for row in self.unit.call("/bookings?status=pending")))
        self.assertEqual(self.user.call(f"/bookings/{booking}/events")[-1]["status"], "expired")
        self.other_unit.call(f"/bookings/{booking}/events", status=403)
        self.unit.call(f"/bookings/{booking}/status", {"action":"approve"}, status=409)

    def test_08_historical_utilization_deducts_maintenance(self):
        equip = self.public.call("/equipment?q=SM-001")[0]
        day = clock().date()
        day -= timedelta(days=day.weekday() + 7)
        begins = str(day - timedelta(days=1)) + "T09:00"
        with self.demo_database() as conn:
            db = Database(conn)
            user = db.one("SELECT id FROM accounts WHERE username='researcher'")["id"]
            operator = db.one("SELECT id FROM accounts WHERE username='lab'")["id"]
            keys = equip["equipment_id"], user, f"{day}T11:00", f"{day}T13:00", begins
            booking = db.write("""INSERT INTO bookings(equipment_id,user_id,starts,ends,purpose,status,created_at)
                VALUES(%s,%s,%s,%s,'利用率验收','completed',%s)""", *keys)
            window = db.write("""INSERT INTO maintenance_windows(equipment_id,starts,ends,reason,created_by,created_at,cancelled_at)
                VALUES(%s,%s,%s,'历史维护',%s,%s,%s)""", equip["equipment_id"],
                f"{day}T09:00", f"{day}T11:00", operator, begins, f"{day}T10:00")
            conn.commit()
            try:
                filters = urlencode({"from": day, "to": day, "category": equip["category_id"], "unit": equip["unit_id"]})
                usage = self.admin.call("/stats?" + filters)["utilization"]
                self.assertEqual(usage["open_hours"], 7)
                self.assertEqual(usage["completed_hours"], 2)
                self.assertEqual(usage["percent"], 28.57)
            finally:
                db.write("DELETE FROM maintenance_windows WHERE id=%s", window)
                db.write("DELETE FROM bookings WHERE id=%s", booking)
                conn.commit()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    args = parser.parse_args()
    BASE, DATA = args.url.rstrip("/"), args.data_dir
    unittest.main(argv=[sys.argv[0]], verbosity=2)
