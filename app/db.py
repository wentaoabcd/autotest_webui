import sqlite3
import os
from datetime import datetime
from typing import Optional, List, Dict, Any

DB_PATH = os.getenv("DATABASE_URL", "sqlite:///./test-panel.db").replace("sqlite:///", "")


def _conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _migrate_columns(cursor):
    cursor.execute("PRAGMA table_info(script_runs)")
    cols = {row[1] for row in cursor.fetchall()}
    additions = [
        ("started_at", "TEXT"),
        ("finished_at", "TEXT"),
        ("error_message", "TEXT"),
        ("config_file", "TEXT"),
        ("duration_sec", "REAL"),
    ]
    for name, typ in additions:
        if name not in cols:
            cursor.execute(f"ALTER TABLE script_runs ADD COLUMN {name} {typ}")


def init_db():
    conn = _conn()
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
        started_at TEXT,
        finished_at TEXT,
        error_message TEXT,
        config_file TEXT,
        duration_sec REAL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(script_group, script_name)
    )
    """
    )
    _migrate_columns(cursor)

    cursor.execute(
        """
    CREATE TABLE IF NOT EXISTS group_settings (
        script_group TEXT PRIMARY KEY,
        default_config TEXT
    )
    """
    )

    cursor.execute(
        """
    CREATE TABLE IF NOT EXISTS script_settings (
        script_group TEXT NOT NULL,
        script_name TEXT NOT NULL,
        config_file TEXT,
        PRIMARY KEY (script_group, script_name)
    )
    """
    )

    cursor.execute(
        """
    CREATE TABLE IF NOT EXISTS test_reports (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        script_group TEXT NOT NULL,
        report_name TEXT NOT NULL,
        report_path TEXT NOT NULL,
        total INTEGER DEFAULT 0,
        passed INTEGER DEFAULT 0,
        failed INTEGER DEFAULT 0,
        created_at TEXT NOT NULL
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
    started_at: Optional[str] = None,
    finished_at: Optional[str] = None,
    error_message: Optional[str] = None,
    config_file: Optional[str] = None,
    duration_sec: Optional[float] = None,
):
    conn = _conn()
    cursor = conn.cursor()

    if run_time is None and status in ("运行中", "成功", "失败"):
        run_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    cursor.execute(
        "SELECT id FROM script_runs WHERE script_group = ? AND script_name = ?",
        (group, name),
    )
    record = cursor.fetchone()

    if record:
        cursor.execute(
            """
        UPDATE script_runs SET
            status = ?,
            run_time = COALESCE(?, run_time),
            log_path = COALESCE(?, log_path),
            started_at = COALESCE(?, started_at),
            finished_at = COALESCE(?, finished_at),
            error_message = COALESCE(?, error_message),
            config_file = COALESCE(?, config_file),
            duration_sec = COALESCE(?, duration_sec)
        WHERE script_group = ? AND script_name = ?
        """,
            (
                status,
                run_time,
                log_path,
                started_at,
                finished_at,
                error_message,
                config_file,
                duration_sec,
                group,
                name,
            ),
        )
    else:
        cursor.execute(
            """
        INSERT INTO script_runs (
            script_group, script_name, status, run_time, log_path,
            started_at, finished_at, error_message, config_file, duration_sec
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
            (
                group,
                name,
                status,
                run_time,
                log_path or "",
                started_at,
                finished_at,
                error_message,
                config_file,
                duration_sec,
            ),
        )

    conn.commit()
    conn.close()


def get_script_status(group: str, name: str) -> dict:
    conn = _conn()
    cursor = conn.cursor()
    cursor.execute(
        """
    SELECT status, run_time, log_path, started_at, finished_at,
           error_message, config_file, duration_sec
    FROM script_runs WHERE script_group = ? AND script_name = ?
    """,
        (group, name),
    )
    result = cursor.fetchone()
    conn.close()

    if result:
        return {
            "status": result["status"],
            "run_time": result["run_time"] or "",
            "log_path": result["log_path"] or "",
            "started_at": result["started_at"] or "",
            "finished_at": result["finished_at"] or "",
            "error_message": result["error_message"] or "",
            "config_file": result["config_file"] or "",
            "duration_sec": result["duration_sec"],
        }
    return {
        "status": "未运行",
        "run_time": "",
        "log_path": "",
        "started_at": "",
        "finished_at": "",
        "error_message": "",
        "config_file": "",
        "duration_sec": None,
    }


def set_group_config(group: str, config_file: Optional[str]):
    conn = _conn()
    cursor = conn.cursor()
    if config_file:
        cursor.execute(
            """
        INSERT INTO group_settings (script_group, default_config) VALUES (?, ?)
        ON CONFLICT(script_group) DO UPDATE SET default_config = excluded.default_config
        """,
            (group, config_file),
        )
    else:
        cursor.execute("DELETE FROM group_settings WHERE script_group = ?", (group,))
    conn.commit()
    conn.close()


def get_group_config(group: str) -> Optional[str]:
    conn = _conn()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT default_config FROM group_settings WHERE script_group = ?",
        (group,),
    )
    row = cursor.fetchone()
    conn.close()
    return row["default_config"] if row else None


def set_script_config(group: str, name: str, config_file: Optional[str]):
    conn = _conn()
    cursor = conn.cursor()
    if config_file:
        cursor.execute(
            """
        INSERT INTO script_settings (script_group, script_name, config_file) VALUES (?, ?, ?)
        ON CONFLICT(script_group, script_name) DO UPDATE SET config_file = excluded.config_file
        """,
            (group, name, config_file),
        )
    else:
        cursor.execute(
            "DELETE FROM script_settings WHERE script_group = ? AND script_name = ?",
            (group, name),
        )
    conn.commit()
    conn.close()


def get_script_config(group: str, name: str) -> Optional[str]:
    conn = _conn()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT config_file FROM script_settings WHERE script_group = ? AND script_name = ?",
        (group, name),
    )
    row = cursor.fetchone()
    conn.close()
    if row and row["config_file"]:
        return row["config_file"]
    return get_group_config(group)


def bind_group_config_to_all_scripts(
    group: str, config_file: Optional[str], script_names: List[str]
):
    """组绑定配置：覆盖组内所有脚本的单独配置"""
    conn = _conn()
    cursor = conn.cursor()
    if not config_file:
        cursor.execute("DELETE FROM group_settings WHERE script_group = ?", (group,))
        cursor.execute(
            "DELETE FROM script_settings WHERE script_group = ?", (group,)
        )
    else:
        cursor.execute(
            """
        INSERT INTO group_settings (script_group, default_config) VALUES (?, ?)
        ON CONFLICT(script_group) DO UPDATE SET default_config = excluded.default_config
        """,
            (group, config_file),
        )
        for name in script_names:
            cursor.execute(
                """
            INSERT INTO script_settings (script_group, script_name, config_file)
            VALUES (?, ?, ?)
            ON CONFLICT(script_group, script_name)
            DO UPDATE SET config_file = excluded.config_file
            """,
                (group, name, config_file),
            )
    conn.commit()
    conn.close()


def get_group_script_configs(group: str) -> Dict[str, str]:
    conn = _conn()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT script_name, config_file FROM script_settings WHERE script_group = ?",
        (group,),
    )
    rows = cursor.fetchall()
    conn.close()
    return {r["script_name"]: r["config_file"] or "" for r in rows}


def save_test_report(
    group: str, report_name: str, report_path: str, total: int, passed: int, failed: int
) -> int:
    conn = _conn()
    cursor = conn.cursor()
    created = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cursor.execute(
        """
    INSERT INTO test_reports (script_group, report_name, report_path, total, passed, failed, created_at)
    VALUES (?, ?, ?, ?, ?, ?, ?)
    """,
        (group, report_name, report_path, total, passed, failed, created),
    )
    rid = cursor.lastrowid
    conn.commit()
    conn.close()
    return rid


def list_test_reports(group: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = _conn()
    cursor = conn.cursor()
    if group:
        cursor.execute(
            """
        SELECT * FROM test_reports WHERE script_group = ? ORDER BY id DESC
        """,
            (group,),
        )
    else:
        cursor.execute("SELECT * FROM test_reports ORDER BY id DESC")
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return rows


def get_dashboard_stats() -> dict:
    from app.paths import BASE_DIR
    import os

    script_count = 0
    for root, _, files in os.walk(BASE_DIR):
        if "__pycache__" in root:
            continue
        for f in files:
            if f.endswith((".py", ".sh")) and f not in (".DS_Store",):
                script_count += 1

    today = datetime.now().strftime("%Y-%m-%d")
    conn = _conn()
    cursor = conn.cursor()
    cursor.execute(
        """
    SELECT COUNT(*) FROM script_runs
    WHERE run_time LIKE ? AND status IN ('成功', '失败', '运行中')
    """,
        (f"{today}%",),
    )
    today_runs = cursor.fetchone()[0]

    cursor.execute(
        "SELECT COUNT(*) FROM script_runs WHERE status = '失败' AND run_time LIKE ?",
        (f"{today}%",),
    )
    today_failed = cursor.fetchone()[0]

    cursor.execute(
        "SELECT COUNT(*) FROM script_runs WHERE status = '运行中'"
    )
    running = cursor.fetchone()[0]

    cursor.execute(
        """
    SELECT script_group, script_name, status, run_time, error_message
    FROM script_runs
    WHERE status IN ('成功', '失败', '运行中')
    ORDER BY COALESCE(finished_at, started_at, run_time) DESC
    LIMIT 10
    """
    )
    recent = [dict(r) for r in cursor.fetchall()]
    conn.close()

    return {
        "script_count": script_count,
        "today_runs": today_runs,
        "today_failed": today_failed,
        "running": running,
        "config_count": len(list_configs_files()),
        "report_count": len(list_test_reports()),
        "recent": recent,
    }


def list_configs_files():
    from app.paths import CONFIG_DIR
    import os

    if not os.path.isdir(CONFIG_DIR):
        return []
    return sorted(
        f
        for f in os.listdir(CONFIG_DIR)
        if os.path.isfile(os.path.join(CONFIG_DIR, f)) and not f.startswith(".")
    )
