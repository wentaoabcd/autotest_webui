"""
一键修复「运行按钮无效 + 改用 SQLite」。
在项目根目录执行: python tools/apply_run_fix.py
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAIN = ROOT / "app" / "main.py"
DB = ROOT / "app" / "db.py"

MAIN_HEADER = '''# PATCH: sqlite-db-v2 — 看到此行说明 main.py 已是修复版
from fastapi import FastAPI, Request, Body, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import PlainTextResponse, HTMLResponse
import os
import shutil
import asyncio
import subprocess
from datetime import datetime
from typing import List, Dict, Optional, Any
import json
import time
import sys

from app.db import init_db, update_script_status, get_script_status
'''

DB_CONTENT = '''# PATCH: sqlite-db-v2 — 看到此行说明 db.py 已是修复版
import sqlite3
import os
from datetime import datetime
from typing import Optional

DB_PATH = os.getenv("DATABASE_URL", "sqlite:///./test-panel.db").replace("sqlite:///", "")


def init_db():
    """初始化数据库表"""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    cursor.execute(
        """
    CREATE TABLE IF NOT EXISTS script_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        script_group TEXT NOT NULL,
        script_name TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT '未运行',
        run_time TEXT,
        log_path TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(script_group, script_name)
    )
    """
    )

    conn.commit()
    conn.close()


def update_script_status(
    group: str,
    name: str,
    status: str,
    log_path: Optional[str] = None,
    run_time: Optional[str] = None,
):
    """更新脚本运行状态"""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    if run_time is None and status in ("运行中", "成功", "失败"):
        run_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    cursor.execute(
        """
    SELECT id FROM script_runs WHERE script_group = ? AND script_name = ?
    """,
        (group, name),
    )
    record = cursor.fetchone()

    if record:
        cursor.execute(
            """
        UPDATE script_runs
        SET status = ?, run_time = COALESCE(?, run_time), log_path = COALESCE(?, log_path)
        WHERE script_group = ? AND script_name = ?
        """,
            (status, run_time, log_path, group, name),
        )
    else:
        cursor.execute(
            """
        INSERT INTO script_runs (script_group, script_name, status, run_time, log_path)
        VALUES (?, ?, ?, ?, ?)
        """,
            (group, name, status, run_time, log_path or ""),
        )

    conn.commit()
    conn.close()


def get_script_status(group: str, name: str) -> dict:
    """获取脚本运行状态"""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    cursor.execute(
        """
    SELECT status, run_time, log_path FROM script_runs
    WHERE script_group = ? AND script_name = ?
    """,
        (group, name),
    )
    result = cursor.fetchone()
    conn.close()

    if result:
        return {
            "status": result[0],
            "run_time": result[1] or "",
            "log_path": result[2] or "",
        }
    return {
        "status": "未运行",
        "run_time": "",
        "log_path": "",
    }
'''


def patch_main(text: str) -> str:
    if "PATCH: sqlite-db-v2" in text and "from app.db import" in text and "MockDB" not in text:
        return text

    # 删除 MockDB 块（旧版）
    start = text.find("# 模拟db模块")
    if start != -1:
        end = text.find("# 环境变量配置")
        if end != -1:
            text = text[:start] + text[end:]

    # 去掉重复的 import datetime 模块（会导致 datetime.now 报错）
    lines = text.splitlines()
    cleaned = []
    seen_datetime_import = False
    for line in lines:
        if line.strip() == "import datetime":
            if seen_datetime_import:
                continue
            seen_datetime_import = True
        cleaned.append(line)
    text = "\n".join(cleaned)

    # 替换文件头到「环境变量配置」之前
    env_idx = text.find("# 环境变量配置")
    if env_idx == -1:
        raise SystemExit("main.py 结构异常，请手动对照 tools/apply_run_fix.py 修改")
    text = MAIN_HEADER + "\n" + text[env_idx:]

    text = text.replace('cmd = ["python3", script_path]', "cmd = [sys.executable, script_path]")
    text = text.replace(
        "background_tasks.add_task(run_script_async, norm_group, name)",
        "asyncio.create_task(run_script_async(norm_group, name))",
    )
    text = text.replace(
        "async def api_run_script(group: str, name: str, background_tasks: BackgroundTasks):",
        "async def api_run_script(group: str, name: str):",
    )
    text = text.replace("datetime.datetime.now()", "datetime.now()")
    if "import sys" not in text.split("# 环境变量配置")[0]:
        pass  # already in MAIN_HEADER
    return text


def main():
    print("项目目录:", ROOT)
    main_text = MAIN.read_text(encoding="utf-8")
    new_main = patch_main(main_text)
    if new_main != main_text:
        MAIN.write_text(new_main, encoding="utf-8")
        print("已更新:", MAIN)
    else:
        print("main.py 无需修改（已是修复版）")

    db_text = DB.read_text(encoding="utf-8")
    if "PATCH: sqlite-db-v2" not in db_text or "log_path" not in db_text:
        DB.write_text(DB_CONTENT, encoding="utf-8")
        print("已更新:", DB)
    else:
        print("db.py 无需修改（已是修复版）")

    print("\n请确认 app/main.py 第 1 行包含: PATCH: sqlite-db-v2")
    print("然后在项目根目录重启: python run.py")


if __name__ == "__main__":
    main()
