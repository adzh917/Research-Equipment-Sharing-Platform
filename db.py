
import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pymysql
from pymysql.cursors import DictCursor

ROOT = Path(__file__).resolve().parent
ZONE = timezone(timedelta(hours=8))


def clock():
    return datetime.now(ZONE).replace(tzinfo=None, second=0, microsecond=0)


def stamp(value=None):
    return (value or clock()).isoformat(timespec="minutes")


def connection(**overrides):
    config = {
        "host": os.getenv("RESEARCH_DB_HOST", "127.0.0.1"),
        "port": int(os.getenv("RESEARCH_DB_PORT", "3306")),
        "user": os.getenv("RESEARCH_DB_USER", "research_app"),
        "password": os.getenv("RESEARCH_DB_PASSWORD", ""),
        "database": os.getenv("RESEARCH_DB_NAME", "research_share"),
        "charset": "utf8mb4",
        "cursorclass": DictCursor,
        "connect_timeout": 5,
        "init_command": "SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED",
    }
    return pymysql.connect(**(config | overrides))


class Database:
    def __init__(self, conn):
        self.conn = conn

    def all(self, sql, *args):
        with self.conn.cursor() as cursor:
            cursor.execute(sql, args or None)
            return cursor.fetchall()

    def one(self, sql, *args):
        rows = self.all(sql, *args)
        return rows[0] if rows else None

    def write(self, sql, *args):
        with self.conn.cursor() as cursor:
            cursor.execute(sql, args or None)
            return cursor.lastrowid


def password_hash(value):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", value.encode(), salt, 600_000)
    return f"{salt.hex()}:{digest.hex()}"


def password_matches(value, encoded):
    salt, digest = encoded.split(":")
    actual = hashlib.pbkdf2_hmac("sha256", value.encode(), bytes.fromhex(salt), 600_000)
    return secrets.compare_digest(actual.hex(), digest)


def install():
    from seed import initialize

    with connection() as conn:
        db = Database(conn)
        for statement in (ROOT / "schema.sql").read_text(encoding="utf-8-sig").split(";"):
            if statement.strip():
                db.write(statement)
        initialize(db)
        conn.commit()
