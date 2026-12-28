
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from db import clock, stamp

UNAVAILABLE = """SELECT equipment_id,starts,ends FROM bookings WHERE status='approved'
                 UNION ALL
                 SELECT equipment_id,starts,ends FROM maintenance_windows WHERE cancelled_at IS NULL"""


class Problem(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def require(row, message="记录不存在", status=404):
    if not row:
        raise Problem(message, status)
    return row


def role(account, *allowed):
    if not account:
        raise Problem("请先登录", 401)
    if account["role"] not in allowed:
        raise Problem("当前账号没有此操作权限", 403)


def field(data, key, label, limit, *, optional=False):
    value = data.get(key, "")
    if not isinstance(value, str):
        raise Problem(f"{label}格式有误")
    value = value.strip()
    if len(value) > limit or (not value and not optional):
        raise Problem(f"{label}须填写且不超过 {limit} 字" if not optional else f"{label}不能超过 {limit} 字")
    return value


def number(data, key, label, lowest=1, highest=2_147_483_647):
    value = str(data.get(key, ""))
    if not re.fullmatch(r"[0-9]{1,10}", value) or not lowest <= int(value) <= highest:
        raise Problem(f"{label}无效")
    return int(value)


def day_value(text):
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            raise ValueError
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        raise Problem("请选择有效的日期") from None


def pagination(query):
    if "page" not in query and "size" not in query:
        return None
    return (number(query, "page", "页码", highest=1_000_000) if "page" in query else 1,
            number(query, "size", "每页数量", highest=100) if "size" in query else 12)


def page_result(db, paging, columns, source, order, params, *, prefix="", prefix_params=(), order_params=()):
    select = prefix + "SELECT " + columns + source + " ORDER BY " + order
    args = (*prefix_params, *params)
    if paging is None:
        return db.all(select, *args, *order_params)
    page, size = paging
    total = db.one(prefix + "SELECT COUNT(*) AS total" + source, *args)["total"]
    page = min(page, max(1, (total + size - 1) // size))
    items = db.all(select + " LIMIT %s OFFSET %s", *args, *order_params, size, (page - 1) * size)
    return {"items": items, "total": total, "page": page, "size": size}


def time_value(text):
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", text):
            raise ValueError
        return datetime.fromisoformat(text)
    except (TypeError, ValueError):
        raise Problem("请选择有效的预约时间") from None


def allowed_time(equip, starts, ends):
    return (
        starts < ends and starts.date() == ends.date()
        and equip["weekdays"] & (1 << starts.weekday())
        and equip["opens"] <= starts.strftime("%H:%M")
        and ends.strftime("%H:%M") <= equip["closes"]
    )


class Catalog:
    def __init__(self, db):
        self.db = db

    def search(self, query):
        filters, params = [], []
        prefix, prefix_params = "", ()
        keyword = field(query, "q", "关键词", 100, optional=True)
        for term in keyword.split():
            escaped = term.replace("!", "!!").replace("%", "!%").replace("_", "!_")
            filters.append("(" + " OR ".join(
                f"p.{col} LIKE %s ESCAPE '!'" for col in ("name", "model", "code", "category", "unit", "lab", "description")
            ) + ")")
            params.extend([f"%{escaped}%"] * 7)
        for key, col in (("category", "category_id"), ("unit", "unit_id"), ("city", "city")):
            if query.get(key):
                filters.append(f"p.{col} = %s")
                params.append(field(query, key, "筛选条件", 60) if key == "city" else number(query, key, "筛选条件"))
        if query.get("date"):
            day = day_value(query["date"])
            if not clock().date() <= day <= clock().date() + timedelta(days=90):
                raise Problem("请选择未来 90 天内的日期")
            filters.append("(p.weekdays & %s) > 0")
            params.append(1 << day.weekday())
            threshold = (clock() + timedelta(minutes=1)).strftime("%H:%M") if day == clock().date() else "00:00"
            if day == clock().date() and threshold == "00:00":
                threshold = "24:00"
            prefix = f"""WITH blocks AS (
                SELECT equipment_id,starts,ends FROM ({UNAVAILABLE}) t WHERE starts < %s AND ends > %s
            ), candidates AS (
                SELECT equipment_id, CONCAT(%s,'T',GREATEST(opens,%s)) AS at_time FROM published_equipment
                UNION ALL SELECT equipment_id,ends FROM blocks
            ) """
            prefix_params = (f"{day + timedelta(days=1)}T00:00", f"{day}T00:00", str(day), threshold)
            filters.append("""EXISTS (SELECT 1 FROM candidates a WHERE a.equipment_id=p.equipment_id
                AND a.at_time >= CONCAT(%s,'T',GREATEST(p.opens,%s)) AND a.at_time < CONCAT(%s,'T',p.closes)
                AND NOT EXISTS (SELECT 1 FROM blocks b WHERE b.equipment_id=p.equipment_id
                                AND b.starts <= a.at_time AND b.ends > a.at_time))""")
            params.extend([str(day), threshold, str(day)])
        where = " WHERE " + " AND ".join(filters) if filters else ""
        result = page_result(
            self.db, pagination(query), "p.*", " FROM published_equipment p" + where,
            "p.equipment_id", params, prefix=prefix, prefix_params=prefix_params
        )
        rows = result if isinstance(result, (list, tuple)) else result["items"]
        if rows:
            ids = ",".join(["%s"] * len(rows))
            totals = self.db.all(
                """SELECT b.equipment_id,COUNT(*) AS completed,COUNT(r.rating) AS review_count,
                          ROUND(AVG(r.rating),1) AS rating
                   FROM bookings b LEFT JOIN reviews r ON r.booking_id=b.id
                   WHERE b.status='completed' AND b.equipment_id IN (""" + ids + ") GROUP BY b.equipment_id",
                *(row["equipment_id"] for row in rows)
            )
            indexed = {row["equipment_id"]: row for row in totals}
            for row in rows:
                row.update(indexed.get(row["equipment_id"], {"completed": 0, "review_count": 0, "rating": None}))
        return result

    @staticmethod
    def free_ranges(equip, reserved, earliest="00:00"):
        start = max(earliest, equip["opens"])
        end = equip["closes"]
        ranges = []
        for block in reserved:
            begins, finishes = block["starts"][11:], block["ends"][11:]
            if finishes <= start or begins >= end:
                continue
            if begins > start:
                ranges.append({"start": start, "end": begins})
            start = max(start, finishes)
        if start < end:
            ranges.append({"start": start, "end": end})
        return ranges

    def detail(self, equipment_id, start_day=None):
        equip = require(self.db.one("SELECT * FROM published_equipment WHERE equipment_id=%s", equipment_id))
        today = clock().date()
        first = day_value(start_day) if start_day else today
        if not today <= first <= today + timedelta(days=90):
            raise Problem("请选择未来 90 天内的日期")
        last = min(first + timedelta(days=7), today + timedelta(days=91))
        booked = self.db.all(
            """SELECT starts,ends FROM bookings WHERE equipment_id=%s AND status='approved'
               AND starts >= %s AND starts < %s ORDER BY starts""", equipment_id, f"{first}T00:00", f"{last}T00:00"
        )
        maintenance = self.db.all(
            """SELECT starts,ends,reason FROM maintenance_windows WHERE equipment_id=%s AND cancelled_at IS NULL
               AND starts < %s AND ends > %s ORDER BY starts""", equipment_id, f"{last}T00:00", f"{first}T00:00"
        )
        schedule = []
        for offset in range((last - first).days):
            day = first + timedelta(days=offset)
            iso = day.isoformat()
            reserved = [b for b in booked if b["starts"].startswith(iso)]
            midnight, next_day = f"{iso}T00:00", f"{day + timedelta(days=1)}T00:00"
            blocked = [
                {"starts": max(m["starts"], midnight),
                 "ends": min(m["ends"], next_day) if m["ends"] < next_day else f"{iso}T24:00",
                 "reason": m["reason"]}
                for m in maintenance if m["starts"] < next_day and m["ends"] > midnight
            ]
            occupied = sorted(reserved + blocked, key=lambda row: row["starts"])
            earliest = (clock() + timedelta(minutes=1)).strftime("%H:%M") if today == day else "00:00"
            if today == day and earliest == "00:00":
                earliest = "24:00"
            free = self.free_ranges(equip, occupied, earliest)
            schedule.append({"date": iso, "weekday": day.weekday(), "reserved": reserved, "maintenance": blocked,
                             "free": free if equip["weekdays"] & (1 << day.weekday()) else []})
        equip["schedule"] = schedule
        equip["completed"] = self.db.one(
            "SELECT COUNT(*) AS total FROM bookings WHERE equipment_id=%s AND status='completed'", equipment_id
        )["total"]
        equip["reviews"] = self.db.all(
            """SELECT r.rating,r.comment,r.at FROM reviews r JOIN bookings b ON b.id=r.booking_id
               WHERE b.equipment_id=%s ORDER BY r.at DESC,r.booking_id DESC""", equipment_id
        )
        return equip

    def submissions(self, account, query):
        role(account, "unit", "admin")
        where, args = [], []
        if account["role"] == "unit":
            where.append("u.id=%s")
            args.append(account["unit_id"])
        if query.get("status"):
            where.append("v.status=%s")
            args.append(field(query, "status", "状态", 20))
        return self.db.all(
            """SELECT v.*,e.code,l.id AS lab_id,l.name AS lab,u.name AS unit,c.name AS category,
                      actor.name AS submitted_name,reviewer.name AS reviewer_name
               FROM equipment_versions v JOIN equipment e ON e.id=v.equipment_id
               JOIN laboratories l ON l.id=e.lab_id JOIN units u ON u.id=l.unit_id
               JOIN categories c ON c.id=v.category_id JOIN accounts actor ON actor.id=v.submitted_by
               LEFT JOIN accounts reviewer ON reviewer.id=v.reviewer_id""" +
            (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY v.id DESC", *args
        )

    def lock_equipment(self, equipment_id):
        return require(self.db.one(
            """SELECT e.id,e.lab_id,l.unit_id FROM equipment e
               JOIN laboratories l ON l.id=e.lab_id WHERE e.id=%s FOR UPDATE OF e""", equipment_id
        ))

    def submit(self, account, data):
        role(account, "unit")
        lab = require(self.db.one(
            "SELECT id FROM laboratories WHERE id=%s AND unit_id=%s", number(data, "lab_id", "实验室"), account["unit_id"]
        ), "请选择本单位实验室")
        values = [field(data, key, label, limit) for key, label, limit in (
            ("name", "仪器名称", 120), ("model", "型号", 100), ("address", "详细地址", 200),
            ("description", "基本介绍", 1500), ("service", "服务说明", 1000), ("contact", "联系方式", 120),
            ("opens", "开放时间", 5), ("closes", "结束时间", 5),
        )]
        opens, closes = values[-2:]
        if any(not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", t) for t in (opens, closes)) or opens >= closes:
            raise Problem("请输入有效的每日开放起止时间")
        coordinates = []
        for key, maxval in (("latitude", 90), ("longitude", 180)):
            try:
                val = Decimal(str(data.get(key, "")))
                if not val.is_finite() or abs(val) > maxval:
                    raise InvalidOperation
                coordinates.append(val.quantize(Decimal(".000001")))
            except InvalidOperation:
                raise Problem("经纬度超出范围或格式无效") from None
        category = number(data, "category_id", "仪器类别")
        require(self.db.one("SELECT id FROM categories WHERE id=%s", category), "仪器类别不存在")
        weekdays = number(data, "weekdays", "每周开放日", 1, 127)
        if data.get("equipment_id"):
            equipment_id = number(data, "equipment_id", "仪器")
            equip = self.lock_equipment(equipment_id)
            if equip["unit_id"] != account["unit_id"]:
                raise Problem("只能填报本单位仪器", 403)
            if equip["lab_id"] != lab["id"]:
                raise Problem("补报时须保留仪器所属实验室")
            if self.db.one("SELECT id FROM equipment_versions WHERE pending_key=%s", equipment_id):
                raise Problem("该仪器已有待审核填报", 409)
        else:
            code = field(data, "code", "仪器编号", 40)
            equipment_id = self.db.write("INSERT INTO equipment(lab_id,code) VALUES(%s,%s)", lab["id"], code)
        name, model, address, description, service, contact, _, _ = values
        submission_id = self.db.write(
            """INSERT INTO equipment_versions(equipment_id,name,category_id,model,address,latitude,longitude,
                   description,service,contact,weekdays,opens,closes,status,submitted_by,submitted_at)
               VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'pending',%s,%s)""",
            equipment_id, name, category, model, address, *coordinates, description, service,
            contact, weekdays, opens, closes, account["id"], stamp()
        )
        return {"id": submission_id, "equipment_id": equipment_id}

    def decide(self, account, version_id, data):
        role(account, "admin")
        version = require(self.db.one("SELECT equipment_id FROM equipment_versions WHERE id=%s", version_id))
        equipment_id = version["equipment_id"]
        self.lock_equipment(equipment_id)
        version = require(self.db.one("SELECT * FROM equipment_versions WHERE id=%s", version_id))
        if version["status"] != "pending":
            raise Problem("该填报已审核", 409)
        decision = data.get("decision")
        if decision not in ("published", "rejected"):
            raise Problem("请选择审核结论")
        reason = field(data, "reason", "审核意见", 500, optional=decision == "published")
        if decision == "published":
            active = self.db.all(
                "SELECT starts,ends FROM bookings WHERE equipment_id=%s AND status='approved' AND ends > %s",
                equipment_id, stamp()
            )
            if any(not allowed_time(version, time_value(b["starts"]), time_value(b["ends"])) for b in active):
                raise Problem("新开放安排与已确认的预约冲突，请退回填报并保留这些预约时段", 409)
            self.db.write("UPDATE equipment_versions SET status='superseded' WHERE published_key=%s", equipment_id)
        self.db.write(
            "UPDATE equipment_versions SET status=%s,reviewer_id=%s,reviewed_at=%s,reason=%s WHERE id=%s",
            decision, account["id"], stamp(), reason or None, version_id
        )
        return {"status": decision}
