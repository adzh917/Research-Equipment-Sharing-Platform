
import os
from datetime import timedelta

from db import clock, password_hash, stamp

CATEGORIES = [
    ("显微成像", "microscope"), ("分析测试", "analysis"), ("材料表征", "materials"),
    ("生物医学", "biology"), ("计量检测", "measure"), ("计算设施", "compute")
]
DEVICES = [
    ("SM-001", 1, 1, "场发射扫描电子显微镜", "ZEISS GeminiSEM 500",
     "适用于金属、陶瓷和半导体等材料的高分辨率表面形貌与微区成分分析。",
     "提供送样测试与现场指导。样品应预先干燥，非导电样品需喷金。"),
    ("FX-002", 2, 1, "高效液相色谱仪", "Agilent 1260 Infinity II",
     "用于有机物与复杂混合样品的分离检测，支持紫外及二极管阵列检测。",
     "可申请方法开发和定量测试服务。请在预约中写明流动相及样品溶剂。"),
    ("CL-003", 3, 2, "高分辨 X 射线衍射仪", "Bruker D8 ADVANCE",
     "提供粉末、薄膜和块体材料的晶体结构及物相分析。",
     "支持常规物相识别与晶格参数分析。送样前请与实验室确认装样方式。"),
    ("SW-004", 4, 3, "激光共聚焦显微镜", "Leica TCS SP8",
     "支持多个荧光通道、时间序列及三维层扫重建。",
     "提供活细胞及固定样品成像服务，预约时请注明荧光染料信息。"),
    ("JL-005", 5, 2, "三坐标测量系统", "ZEISS CONTURA",
     "用于复杂精密零件的三维几何尺寸与形位误差检测。",
     "需同时提供图纸与被测工件，并注明公差等级。"),
    ("JS-006", 6, 3, "GPU 高性能计算节点", "NVIDIA A100",
     "面向并行计算、图像处理与计算模拟的共享计算设施。",
     "预约通过后由管理单位提供任务提交方式。"),
]


def initialize(db):
    if db.one("SELECT id FROM accounts LIMIT 1"):
        return
    for name, icon in CATEGORIES:
        db.write("INSERT INTO categories(name,icon) VALUES(%s,%s)", name, icon)

    admin_password = os.getenv("RESEARCH_ADMIN_PASSWORD")
    demo = os.getenv("RESEARCH_DEMO") == "1"
    if not demo and (not admin_password or len(admin_password) < 8):
        raise ValueError("首次初始化请设置 RESEARCH_ADMIN_PASSWORD，至少 8 个字符。")
    admin = db.write(
        "INSERT INTO accounts(username,password,name,role) VALUES(%s,%s,'平台主管','admin')",
        "admin", password_hash(admin_password or "Demo2026!")
    )
    if not demo:
        return

    lab_ids, operators = [], []
    for name, city, laboratory, username in (
        ("北辰大学", "天津", "先进材料表征中心", "lab"),
        ("海河科研院", "天津", "化学分析与测试实验室", "lab2"),
        ("启明研究所", "石家庄", "生物成像与计算实验室", "lab3"),
    ):
        unit = db.write("INSERT INTO units(name,city) VALUES(%s,%s)", name, city)
        lab_ids.append(db.write("INSERT INTO laboratories(unit_id,name) VALUES(%s,%s)", unit, laboratory))
        operators.append(db.write(
            "INSERT INTO accounts(username,password,name,role,unit_id) VALUES(%s,%s,%s,'unit',%s)",
            username, password_hash("Demo2026!"), name + "设备管理员", unit
        ))
    user = db.write(
        "INSERT INTO accounts(username,password,name,role) VALUES('researcher',%s,'林晓','user')",
        password_hash("Demo2026!")
    )
    places = [
        ("天津市北辰区双口镇 · 材料楼 201 室", 39.2305, 117.0831),
        ("天津市南开区科研西路 · 实验楼 308 室", 39.1095, 117.1692),
        ("石家庄市裕华区 · 科研楼 A 座 406 室", 38.0197, 114.5408)
    ]
    ids = []
    published_at = stamp(clock().replace(hour=9, minute=0) - timedelta(days=14))
    for code, category, lab, name, model, description, service in DEVICES:
        equip = db.write("INSERT INTO equipment(lab_id,code) VALUES(%s,%s)", lab_ids[lab - 1], code)
        ids.append(equip)
        address, lat, lon = places[lab - 1]
        db.write(
            """INSERT INTO equipment_versions(equipment_id,name,category_id,model,address,latitude,
               longitude,description,service,contact,weekdays,opens,closes,status,submitted_by,
               submitted_at,reviewer_id,reviewed_at)
               VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,'平台预约后由实验室联系',31,'09:00','17:00',
                      'published',%s,%s,%s,%s)""",
            equip, name, category, model, address, lat, lon, description, service,
            operators[lab - 1], published_at, admin, published_at
        )

    past = clock().replace(hour=10, minute=0) - timedelta(days=4)
    for item, rating, comment in ((0, 5, "设备状态稳定，老师提前发来了样品准备说明。"),
                                  (1, 4, "检测过程顺利，实验室及时反馈了结果。")):
        booking = db.write(
            """INSERT INTO bookings(equipment_id,user_id,starts,ends,purpose,status,created_at)
               VALUES(%s,%s,%s,%s,'演示样品测试','completed',%s)""",
            ids[item], user, stamp(past), stamp(past + timedelta(hours=1)), stamp(past - timedelta(days=2))
        )
        for actor, state, at in (
            (user, "pending", past - timedelta(days=2)),
            (operators[0], "approved", past - timedelta(days=1)),
            (operators[0], "completed", past + timedelta(hours=1))
        ):
            db.write("INSERT INTO booking_events(booking_id,actor_id,status,at) VALUES(%s,%s,%s,%s)",
                     booking, actor, state, stamp(at))
        db.write("INSERT INTO reviews(booking_id,rating,comment,at) VALUES(%s,%s,%s,%s)",
                 booking, rating, comment, stamp(past + timedelta(hours=2)))

    for title, body, source in (
        ("科研设备预约服务已开放", "在仪器详情查看开放日程与送样要求，提交预约后请关注审核结果。", "local"),
        ("全国科研仪器开放共享动态", "此条为演示动态。主管部门可录入国家平台发布的最新通知及原文信息。", "national")
    ):
        db.write("INSERT INTO announcements(title,body,source,publisher_id,created_at) VALUES(%s,%s,%s,%s,%s)",
                 title, body, source, admin, stamp())
