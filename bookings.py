
from datetime import timedelta

from db import clock, stamp
from services import Catalog, Problem, allowed_time, field, number, require, role, time_value


class Bookings:
    def __init__(self, db):
        self.db = db
        self.catalog = Catalog(db)

    def record(self, booking, actor, status, note=None):
        self.db.write(
            "INSERT INTO booking_events(booking_id,actor_id,status,note,at) VALUES(%s,%s,%s,%s,%s)",
            booking, actor, status, note, stamp()
        )

    def list(self, account, query):
        role(account, "user", "unit")
        where, args = ("b.user_id", account["id"]) if account["role"] == "user" else ("l.unit_id", account["unit_id"])
        filters, values = [f"{where}=%s"], [args]
        if query.get("status"):
            filters.append("b.status=%s")
            values.append(field(query, "status", "订单状态", 20))
        rows = self.db.all(
            """SELECT b.*,p.name AS equipment,u.name AS applicant,l.name AS lab,r.rating,r.comment
               FROM bookings b JOIN published_equipment p ON p.equipment_id=b.equipment_id
               JOIN accounts u ON u.id=b.user_id JOIN laboratories l ON l.id=p.lab_id
               LEFT JOIN reviews r ON r.booking_id=b.id WHERE """ + " AND ".join(filters) +
            " ORDER BY (b.status='pending') DESC,b.id DESC", *values
        )
        for item in rows:
            item["events"] = self.db.all(
                """SELECT e.status,e.note,e.at,a.name AS actor FROM booking_events e
                   JOIN accounts a ON a.id=e.actor_id WHERE e.booking_id=%s ORDER BY e.id""", item["id"]
            )
        return rows

    def check_overlap(self, equip, starts, ends, *, user=None):
        filters, args = "", []
        if user is not None:
            filters = " OR (status='pending' AND user_id=%s)"
            args.append(user)
        if self.db.one(
            """SELECT id FROM bookings WHERE equipment_id=%s AND starts < %s AND ends > %s
               AND (status='approved'""" + filters + ") LIMIT 1",
            equip, ends, starts, *args
        ):
            raise Problem("所选时段已被占用，或你已提交了相同设备的重叠预约", 409)

    def create(self, account, equipment_id, data):
        role(account, "user")
        start, end = time_value(data.get("starts")), time_value(data.get("ends"))
        self.catalog.lock_equipment(equipment_id)
        equip = require(self.db.one("SELECT * FROM published_equipment WHERE equipment_id=%s", equipment_id))
        if start <= clock() or start.date() > clock().date() + timedelta(days=90):
            raise Problem("请选择未来 90 天内的预约时间")
        if not allowed_time(equip, start, end):
            raise Problem("预约时段须在同一开放日的开放时间内，且结束晚于开始")
        self.check_overlap(equipment_id, stamp(start), stamp(end), user=account["id"])
        purpose = field(data, "purpose", "使用目的", 600)
        booking = self.db.write(
            """INSERT INTO bookings(equipment_id,user_id,starts,ends,purpose,status,created_at)
               VALUES(%s,%s,%s,%s,%s,'pending',%s)""",
            equipment_id, account["id"], stamp(start), stamp(end), purpose, stamp()
        )
        self.record(booking, account["id"], "pending")
        return {"id": booking, "status": "pending"}

    def update(self, account, booking_id, data):
        role(account, "user", "unit")
        link = require(self.db.one("SELECT equipment_id FROM bookings WHERE id=%s", booking_id))
        equipment_id = link["equipment_id"]
        ownership = self.catalog.lock_equipment(equipment_id)
        booking = require(self.db.one("SELECT * FROM bookings WHERE id=%s", booking_id))
        unit_action = account["role"] == "unit"
        if unit_action and account["unit_id"] != ownership["unit_id"]:
            raise Problem("只能处理本单位的预约", 403)
        if not unit_action and account["id"] != booking["user_id"]:
            raise Problem("只能处理自己的预约", 403)
        action = data.get("action")
        old = booking["status"]
        note = None
        if action == "approve" and unit_action and old == "pending":
            start, end = time_value(booking["starts"]), time_value(booking["ends"])
            equip = require(self.db.one("SELECT * FROM published_equipment WHERE equipment_id=%s", equipment_id))
            if start <= clock() or not allowed_time(equip, start, end):
                raise Problem("该时段已过期或超出当前开放安排，请说明原因后拒绝", 409)
            self.check_overlap(equipment_id, booking["starts"], booking["ends"])
            new = "approved"
        elif action == "reject" and unit_action and old == "pending":
            note = field(data, "reason", "拒绝理由", 500)
            new = "rejected"
        elif action == "complete" and unit_action and old == "approved":
            if booking["ends"] > stamp():
                raise Problem("预约结束后才能确认服务完成", 409)
            new = "completed"
        elif action == "cancel" and not unit_action and (
            old == "pending" or (old == "approved" and booking["starts"] > stamp())
        ):
            new = "cancelled"
        else:
            raise Problem("当前状态不支持此操作", 409)
        self.db.write("UPDATE bookings SET status=%s,reason=%s WHERE id=%s", new, note, booking_id)
        self.record(booking_id, account["id"], new, note)
        return {"status": new}

    def review(self, account, booking_id, data):
        role(account, "user")
        booking = require(self.db.one("SELECT * FROM bookings WHERE id=%s FOR UPDATE", booking_id))
        if account["id"] != booking["user_id"]:
            raise Problem("只能评价自己的预约", 403)
        if booking["status"] != "completed":
            raise Problem("服务完成后才能评价", 409)
        if self.db.one("SELECT booking_id FROM reviews WHERE booking_id=%s", booking_id):
            raise Problem("该预约已评价", 409)
        self.db.write(
            "INSERT INTO reviews(booking_id,rating,comment,at) VALUES(%s,%s,%s,%s)",
            booking_id, number(data, "rating", "分数", 1, 5), field(data, "comment", "评价", 800), stamp()
        )
        return {"status": "reviewed"}
