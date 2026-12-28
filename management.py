
import re

from db import password_hash, stamp
from services import Problem, field, number, require, role


def credentials(data, *, adding=True):
    username = field(data, "username", "账号", 40, optional=not adding)
    if adding and not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.@-]{2,39}", username):
        raise Problem("账号须为 3–40 个字母、数字或常见连接符")
    password = data.get("password", "")
    if not isinstance(password, str) or ((password or adding) and not 8 <= len(password) <= 128):
        raise Problem("密码须为 8–128 个字符")
    return username, password


class Management:
    def __init__(self, db):
        self.db = db

    def accounts(self, account, query):
        role(account, "admin")
        selected_role = query.get("role", "")
        return self.db.all(
            """SELECT a.id,a.username,a.name,a.role,a.active,a.unit_id,u.name AS unit FROM accounts a
               LEFT JOIN units u ON u.id=a.unit_id WHERE a.role IN ('user','unit')""" +
            (" AND a.role=%s" if selected_role else "") + " ORDER BY a.id DESC",
            *((selected_role,) if selected_role else ())
        )

    def add_account(self, account, data, registration=False):
        if not registration:
            role(account, "admin")
        username, password = credentials(data)
        name = field(data, "name", "显示名称", 80)
        kind = "user" if registration else data.get("role")
        if kind not in ("user", "unit"):
            raise Problem("请选择普通用户或管理单位")
        unit_id = None
        if kind == "unit":
            unit_id = number(data, "unit_id", "管理单位")
            require(self.db.one("SELECT id FROM units WHERE id=%s", unit_id), "管理单位不存在")
        return {"id": self.db.write(
            "INSERT INTO accounts(username,password,name,role,unit_id) VALUES(%s,%s,%s,%s,%s)",
            username, password_hash(password), name, kind, unit_id
        )}

    def update_account(self, account, user_id, data):
        role(account, "admin")
        user = require(self.db.one("SELECT id,role FROM accounts WHERE id=%s FOR UPDATE", user_id))
        if user["role"] == "admin":
            raise Problem("此处仅管理普通用户和管理单位账号", 403)
        name = field(data, "name", "显示名称", 80)
        active = number(data, "active", "账号状态", 0, 1)
        _, password = credentials(data, adding=False)
        self.db.write("UPDATE accounts SET name=%s,active=%s WHERE id=%s", name, active, user_id)
        if password:
            self.db.write("UPDATE accounts SET password=%s WHERE id=%s", password_hash(password), user_id)
        if password or not active:
            self.db.write("DELETE FROM sessions WHERE account_id=%s", user_id)
        return {"id": user_id}

    def add_unit(self, account, data):
        role(account, "admin")
        return {"id": self.db.write("INSERT INTO units(name,city) VALUES(%s,%s)",
                                    field(data, "name", "单位名称", 120), field(data, "city", "城市", 60))}

    def labs(self, account):
        role(account, "unit")
        return self.db.all("SELECT id,name FROM laboratories WHERE unit_id=%s ORDER BY name", account["unit_id"])

    def add_lab(self, account, data):
        role(account, "unit")
        return {"id": self.db.write("INSERT INTO laboratories(unit_id,name) VALUES(%s,%s)", account["unit_id"],
                                    field(data, "name", "实验室名称", 120))}

    def announcements(self):
        return self.db.all(
            "SELECT id,title,body,source,created_at FROM announcements ORDER BY id DESC"
        )

    def publish(self, account, data):
        role(account, "admin")
        source = data.get("source")
        if source not in ("local", "national"):
            raise Problem("请选择平台动态类别")
        return {"id": self.db.write(
            "INSERT INTO announcements(title,body,source,publisher_id,created_at) VALUES(%s,%s,%s,%s,%s)",
            field(data, "title", "标题", 120), field(data, "body", "正文", 5000), source, account["id"], stamp()
        )}

    def suggestions(self, account):
        role(account, "user", "unit", "admin")
        admin = account["role"] == "admin"
        return self.db.all(
            """SELECT s.*,a.name AS author,a.role AS author_role FROM suggestions s
               JOIN accounts a ON a.id=s.author_id""" + ("" if admin else " WHERE s.author_id=%s") +
            " ORDER BY s.id DESC", *(() if admin else (account["id"],))
        )

    def suggest(self, account, data):
        role(account, "user", "unit")
        dest = data.get("destination")
        if dest not in ("local", "national"):
            raise Problem("请选择建议对象")
        return {"id": self.db.write(
            "INSERT INTO suggestions(author_id,destination,subject,body,created_at) VALUES(%s,%s,%s,%s,%s)",
            account["id"], dest, field(data, "subject", "标题", 120), field(data, "body", "建议内容", 4000), stamp()
        )}

    def respond(self, account, suggestion_id, data):
        role(account, "admin")
        item = require(self.db.one("SELECT * FROM suggestions WHERE id=%s FOR UPDATE", suggestion_id))
        action = data.get("action")
        if action == "reply":
            self.db.write(
                "UPDATE suggestions SET reply=%s,handled_by=%s,handled_at=%s WHERE id=%s",
                field(data, "reply", "回复内容", 1000), account["id"], stamp(), suggestion_id
            )
        elif action == "forward":
            if item["destination"] != "national" or item["forwarded_at"]:
                raise Problem("只有未转报的国家平台建议可登记转报", 409)
            self.db.write("UPDATE suggestions SET forwarded_at=%s,forwarding_note=%s WHERE id=%s", stamp(),
                          field(data, "note", "转报渠道及凭证", 500), suggestion_id)
        else:
            raise Problem("处理操作有误")
        return {"id": suggestion_id}

    def stats(self, account):
        role(account, "admin")
        return {
            "summary": self.db.one(
                """SELECT (SELECT COUNT(*) FROM published_equipment) AS published,
                          (SELECT COUNT(*) FROM equipment_versions WHERE status='pending') AS pending,
                          (SELECT COUNT(*) FROM units) AS units,
                          (SELECT COUNT(*) FROM bookings) AS bookings,
                          (SELECT COUNT(*) FROM accounts WHERE role='user' AND active=1) AS users,
                          (SELECT ROUND(AVG(rating),1) FROM reviews) AS rating"""
            ),
            "categories": self.db.all(
                """SELECT c.name,COUNT(p.equipment_id) AS total FROM categories c
                   LEFT JOIN published_equipment p ON p.category_id=c.id GROUP BY c.id,c.name ORDER BY total DESC,c.id"""
            ),
            "cities": self.db.all("SELECT city AS name,COUNT(*) AS total FROM published_equipment GROUP BY city ORDER BY total DESC"),
            "units": self.db.all(
                """SELECT u.name,COUNT(p.equipment_id) AS total FROM units u
                   LEFT JOIN published_equipment p ON p.unit_id=u.id GROUP BY u.id,u.name ORDER BY total DESC,u.id"""
            ),
            "bookings": self.db.all("SELECT status AS name,COUNT(*) AS total FROM bookings GROUP BY status")
        }
