
from datetime import timedelta

from db import clock, stamp
from services import Catalog, Problem, allowed_time, field, number, page_result, pagination, require, role, time_value

EXPIRED = "CASE WHEN b.status='pending' AND b.starts<=%s THEN 'expired' ELSE b.status END"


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
        now = stamp()
        if query.get("status"):
            filters.append(f"({EXPIRED})=%s")
            values.extend([now, field(query, "status", "订单状态", 20)])
        paging = pagination(query)
        rows = page_result(
            self.db, paging, "b.*,p.name AS equipment,u.name AS applicant,l.name AS lab,r.rating,r.comment",
            """
               FROM bookings b JOIN published_equipment p ON p.equipment_id=b.equipment_id
               JOIN accounts u ON u.id=b.user_id JOIN laboratories l ON l.id=p.lab_id
               LEFT JOIN reviews r ON r.booking_id=b.id WHERE """ + " AND ".join(filters),
            "(b.status='pending' AND b.starts > %s) DESC,b.id DESC", values, order_params=(now,)
        )
        items = rows["items"] if paging else rows
        for item in items:
            if item["status"] == "pending" and item["starts"] <= now:
                item.update(status="expired", reason="预约开始前未完成审核")
            if not paging:
                item["events"] = self.events(item)
        return rows

    def events(self, booking):
        rows = list(self.db.all(
            """SELECT e.status,e.note,e.at,a.name AS actor FROM booking_events e
               JOIN accounts a ON a.id=e.actor_id WHERE e.booking_id=%s ORDER BY e.id""", booking["id"]
        ))
        if booking["status"] == "expired" or (booking["status"] == "pending" and booking["starts"] <= stamp()):
            rows.append({"status": "expired", "at": booking["starts"], "actor": "系统", "note": "预约开始前未完成审核"})
        return rows

    def history(self, account, booking_id):
        role(account, "user", "unit")
        item = require(self.db.one(
            """SELECT b.id,b.status,b.starts,b.user_id,l.unit_id FROM bookings b
               JOIN equipment e ON e.id=b.equipment_id JOIN laboratories l ON l.id=e.lab_id
               WHERE b.id=%s""", booking_id
        ))
        owned = item["user_id"] == account["id"] if account["role"] == "user" else item["unit_id"] == account["unit_id"]
        if not owned:
            raise Problem("无权查看此预约的处理记录", 403)
        return self.events(item)

    def check_overlap(self, equip, starts, ends, *, user=None):
        if self.db.one(
            """SELECT id FROM maintenance_windows WHERE equipment_id=%s AND cancelled_at IS NULL
               AND starts < %s AND ends > %s LIMIT 1""", equip, ends, starts
        ):
            raise Problem("设备在该时段停用维护，请重新选择时间", 409)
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
        now = clock()
        if start <= now:
            raise Problem("预约开始时间已到，请重新选择时段", 409)
        if start.date() > now.date() + timedelta(days=90):
            raise Problem("请选择未来 90 天内的预约时间")
        if not allowed_time(equip, start, end):
            raise Problem("预约时段须在同一开放日的开放时间内，且结束晚于开始", 409)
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
        if old == "pending" and booking["starts"] <= stamp():
            raise Problem("预约已过期，请重新选择时间", 409)
        note = None
        if action == "approve" and unit_action and old == "pending":
            start, end = time_value(booking["starts"]), time_value(booking["ends"])
            equip = require(self.db.one("SELECT * FROM published_equipment WHERE equipment_id=%s", equipment_id))
            if not allowed_time(equip, start, end):
                raise Problem("该时段超出当前开放安排，请说明原因后拒绝", 409)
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

    def maintenance_owner(self, account, equipment_id):
        role(account, "unit")
        ownership = self.catalog.lock_equipment(equipment_id)
        if ownership["unit_id"] != account["unit_id"]:
            raise Problem("只能管理本单位设备的维护安排", 403)
        require(self.db.one("SELECT equipment_id FROM published_equipment WHERE equipment_id=%s", equipment_id))

    def maintenance(self, account, equipment_id):
        self.maintenance_owner(account, equipment_id)
        return self.db.all(
            """SELECT id,starts,ends,reason,cancelled_at FROM maintenance_windows
               WHERE equipment_id=%s ORDER BY starts DESC,id DESC""", equipment_id
        )

    def add_maintenance(self, account, equipment_id, data):
        self.maintenance_owner(account, equipment_id)
        now = stamp()
        start, end = time_value(data.get("starts")), time_value(data.get("ends"))
        starts, ends = stamp(start), stamp(end)
        if starts < now or start >= end:
            raise Problem("维护须从当前时间起安排，结束时间须晚于开始")
        reason = field(data, "reason", "维护原因", 460)
        if self.db.one(
            """SELECT id FROM maintenance_windows WHERE equipment_id=%s AND cancelled_at IS NULL
               AND starts < %s AND ends > %s LIMIT 1""", equipment_id, ends, starts
        ):
            raise Problem("该时段已有维护安排，请调整时间", 409)
        affected = self.db.all(
            """SELECT b.id,b.starts,b.ends,a.name AS applicant FROM bookings b JOIN accounts a ON a.id=b.user_id
               WHERE b.equipment_id=%s AND b.status='approved' AND b.starts < %s AND b.ends > %s ORDER BY b.id""",
            equipment_id, ends, starts
        )
        if any(row["starts"] <= now for row in affected):
            raise Problem("维护时段与正在使用的预约重叠，请调整时间", 409)
        if affected and data.get("confirmed_ids") != [row["id"] for row in affected]:
            return {"affected": affected}
        window = self.db.write(
            """INSERT INTO maintenance_windows(equipment_id,starts,ends,reason,created_by,created_at)
               VALUES(%s,%s,%s,%s,%s,%s)""", equipment_id, starts, ends, reason, account["id"], now
        )
        note = "设备停用维护：" + reason
        for row in affected:
            self.db.write("UPDATE bookings SET status='cancelled',reason=%s WHERE id=%s", note, row["id"])
            self.record(row["id"], account["id"], "cancelled", note)
        return {"id": window, "cancelled_count": len(affected)}

    def cancel_maintenance(self, account, window_id, data):
        role(account, "unit")
        window = require(self.db.one("SELECT equipment_id FROM maintenance_windows WHERE id=%s", window_id))
        self.maintenance_owner(account, window["equipment_id"])
        window = require(self.db.one("SELECT ends,cancelled_at FROM maintenance_windows WHERE id=%s", window_id))
        if window["cancelled_at"] or window["ends"] <= stamp():
            raise Problem("维护已结束或取消", 409)
        self.db.write("UPDATE maintenance_windows SET cancelled_at=%s,cancelled_by=%s WHERE id=%s",
                      stamp(), account["id"], window_id)
        return {"id": window_id}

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
