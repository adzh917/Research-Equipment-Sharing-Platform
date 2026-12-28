
"""Start a loopback-only MySQL instance dedicated to this demo."""
import argparse
import json
import os
import secrets
import shutil
import socket
import subprocess
import time
from pathlib import Path

import pymysql

from app import run
from db import ROOT, Database, connection, install


def free_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def configuration(directory):
    path = directory / "mysql-credentials.json"
    if not path.exists():
        config = {"root": secrets.token_urlsafe(32), "app": secrets.token_urlsafe(32)}
        path.write_text(json.dumps(config), encoding="utf-8")
    return json.loads(path.read_text(encoding="utf-8"))


def wait_for_mysql(process):
    for _ in range(100):
        if process.poll() is not None:
            break
        try:
            with connection() as conn:
                Database(conn).one("SELECT 1")
            return
        except pymysql.MySQLError:
            time.sleep(.25)
    raise RuntimeError("独立 MySQL 实例启动失败，请查看 .runtime/mysql.log。")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--data-dir", type=Path, default=ROOT / ".runtime")
    options = parser.parse_args()
    mysqld = os.getenv("RESEARCH_MYSQLD") or shutil.which("mysqld")
    if not mysqld:
        parser.error("找不到 mysqld，请将 MySQL 8.0 的 bin 目录加入 PATH，或设置 RESEARCH_MYSQLD。")
    directory = options.data_dir.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    data = directory / "mysql-data"
    config = configuration(directory)
    log_path = directory / "mysql.log"
    data.mkdir(exist_ok=True)
    core = [mysqld, "--no-defaults", "--datadir=."]
    windows_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    with log_path.open("ab") as log:
        if not (data / "mysql.ibd").is_file():
            print("正在初始化本项目的 MySQL 数据目录…", flush=True)
            subprocess.run(core + ["--initialize-insecure", "--console"], cwd=data, stdout=log, stderr=log,
                           creationflags=windows_flags, check=True)
        init_sql = data / "initialize-on-start.sql"
        init_sql.write_text(
            f"ALTER USER 'root'@'localhost' IDENTIFIED BY '{config['root']}';\n"
            "CREATE DATABASE IF NOT EXISTS research_share CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;\n"
            f"CREATE USER IF NOT EXISTS 'research_app'@'127.0.0.1' IDENTIFIED BY '{config['app']}';\n"
            "GRANT ALL ON research_share.* TO 'research_app'@'127.0.0.1';\n",
            encoding="ascii"
        )
        db_port = free_port()
        os.environ.update({
            "RESEARCH_DB_HOST": "127.0.0.1", "RESEARCH_DB_PORT": str(db_port),
            "RESEARCH_DB_NAME": "research_share", "RESEARCH_DB_USER": "research_app",
            "RESEARCH_DB_PASSWORD": config["app"], "RESEARCH_ADMIN_PASSWORD": "Demo2026!", "RESEARCH_DEMO": "1"
        })
        process = subprocess.Popen(
            core + ["--bind-address=127.0.0.1", f"--port={db_port}", "--mysqlx=OFF",
                    f"--init-file=./{init_sql.name}", "--console"], cwd=data, stdout=log, stderr=log,
            creationflags=windows_flags
        )
        try:
            wait_for_mysql(process)
            init_sql.unlink(missing_ok=True)
            install()
            run("127.0.0.1", options.port, demo=True, open_browser=not options.no_browser)
        finally:
            init_sql.unlink(missing_ok=True)
            if process.poll() is None:
                try:
                    with connection(user="root", password=config["root"], database=None) as conn:
                        Database(conn).write("SHUTDOWN")
                    process.wait(timeout=15)
                except (pymysql.MySQLError, subprocess.TimeoutExpired):
                    process.terminate()
                    process.wait(timeout=10)


if __name__ == "__main__":
    main()
