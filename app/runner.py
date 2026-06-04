import asyncio
import os
import re
import sys
import time
import subprocess
from datetime import datetime
from typing import Optional, List, Dict, Any

from fastapi import HTTPException

from app.paths import BASE_DIR, LOG_DIR, CONFIG_DIR
from app import db

PARALLEL_LIMIT = 10
_parallel_semaphore: Optional[asyncio.Semaphore] = None


def get_parallel_semaphore() -> asyncio.Semaphore:
    global _parallel_semaphore
    if _parallel_semaphore is None:
        _parallel_semaphore = asyncio.Semaphore(PARALLEL_LIMIT)
    return _parallel_semaphore


def normalize_group(group: str) -> str:
    return "根目录" if group in ["/", "根目录"] else group.strip()


def sanitize_path(base: str, *parts: str) -> str:
    full_path = os.path.abspath(os.path.join(base, *parts))
    if not full_path.startswith(os.path.abspath(base)):
        raise HTTPException(status_code=403, detail="非法路径访问")
    return full_path


def resolve_config_path(config_file: Optional[str]) -> Optional[str]:
    if not config_file:
        return None
    name = os.path.basename(config_file)
    path = sanitize_path(CONFIG_DIR, name)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"配置文件不存在: {name}")
    return path


def build_command(script_path: str, name: str, config_path: Optional[str]) -> List[str]:
    if name.endswith(".py"):
        cmd = [sys.executable, script_path]
    elif name.endswith(".sh"):
        if sys.platform == "win32":
            cmd = ["bash", script_path]
        else:
            cmd = ["bash", script_path]
    else:
        raise ValueError("不支持的脚本类型（仅支持 .py 和 .sh）")
    if config_path:
        cmd.append(config_path)
    return cmd


def analyze_failure(returncode: int, log_text: str, exc: Optional[Exception]) -> str:
    if exc:
        return str(exc)
    if returncode != 0:
        lines = log_text.strip().splitlines()
        for line in reversed(lines[-30:]):
            line = line.strip()
            if not line:
                continue
            if any(
                k in line
                for k in (
                    "Error",
                    "error",
                    "Exception",
                    "Traceback",
                    "FAILED",
                    "失败",
                    "AssertionError",
                )
            ):
                return line[:500]
        return f"进程退出码 {returncode}"
    error_markers = re.compile(
        r"(Traceback \(most recent|Unhandled exception|AssertionError|"
        r"Exception:|ERROR:|CRITICAL:|\[FAIL\]|测试失败)",
        re.I,
    )
    if error_markers.search(log_text):
        for line in reversed(log_text.splitlines()[-20:]):
            if error_markers.search(line):
                return line.strip()[:500]
        return "日志中检测到异常信息"
    return ""


async def run_script_async(
    group: str,
    name: str,
    config_file: Optional[str] = None,
) -> Dict[str, Any]:
    """运行单个脚本，返回运行结果摘要"""
    group = normalize_group(group)
    started = datetime.now()
    started_str = started.strftime("%Y-%m-%d %H:%M:%S")
    t0 = time.time()

    if config_file is None:
        config_file = db.get_script_config(group, name)

    result = {
        "group": group,
        "name": name,
        "status": "失败",
        "error_message": "",
        "log_path": "",
        "config_file": config_file or "",
        "duration_sec": 0,
    }

    try:
        if group == "根目录":
            script_path = sanitize_path(BASE_DIR, name)
        else:
            script_path = sanitize_path(BASE_DIR, group, name)
    except HTTPException as e:
        db.update_script_status(
            group,
            name,
            "失败",
            error_message=e.detail,
            started_at=started_str,
            finished_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            config_file=config_file,
        )
        result["error_message"] = e.detail
        return result

    if not os.path.isfile(script_path):
        msg = f"脚本 {name} 不存在"
        db.update_script_status(
            group,
            name,
            "失败",
            error_message=msg,
            started_at=started_str,
            finished_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            config_file=config_file,
        )
        result["error_message"] = msg
        return result

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_group_dir = LOG_DIR if group == "根目录" else sanitize_path(LOG_DIR, group)
    log_script_dir = sanitize_path(
        log_group_dir, f"{os.path.splitext(name)[0]}_{timestamp}"
    )
    os.makedirs(log_script_dir, exist_ok=True)
    log_file_path = sanitize_path(log_script_dir, f"{name}.log")

    db.update_script_status(
        group,
        name,
        "运行中",
        log_script_dir,
        started_str,
        started_at=started_str,
        finished_at=None,
        error_message="",
        config_file=config_file,
        duration_sec=0,
    )

    log_text = ""
    returncode = -1
    status = "失败"
    error_message = ""

    try:
        config_path = resolve_config_path(config_file) if config_file else None
        cmd = build_command(script_path, name, config_path)

        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=os.path.dirname(script_path) or ".",
            env=os.environ.copy(),
        )

        with open(log_file_path, "w", encoding="utf-8") as f:
            f.write(f"[{started_str}] 执行命令: {' '.join(cmd)}\n")
            if config_file:
                f.write(f"[{started_str}] 配置文件: {config_file}\n")
            f.flush()
            while True:
                line = await process.stdout.readline()
                if not line:
                    break
                text = line.decode("utf-8", errors="ignore")
                log_text += text
                f.write(text)
                f.flush()

        returncode = await process.wait()
        err_hint = analyze_failure(returncode, log_text, None)
        if returncode != 0:
            status = "失败"
            error_message = err_hint or f"进程退出码 {returncode}"
        elif err_hint:
            status = "失败"
            error_message = err_hint
        else:
            status = "成功"
            error_message = ""

    except Exception as e:
        status = "失败"
        error_message = str(e)
        with open(log_file_path, "a", encoding="utf-8") as f:
            f.write(f"\n[{datetime.now()}] 执行出错：{error_message}\n")

    finished_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    duration = round(time.time() - t0, 2)

    db.update_script_status(
        group,
        name,
        status,
        log_script_dir,
        finished_str,
        started_at=started_str,
        finished_at=finished_str,
        error_message=error_message,
        config_file=config_file,
        duration_sec=duration,
    )

    result.update(
        {
            "status": status,
            "error_message": error_message,
            "log_path": log_script_dir,
            "duration_sec": duration,
        }
    )
    return result


async def run_batch(
    items: List[Dict[str, str]],
    mode: str,
    interval_sec: float,
    group: str,
) -> Dict[str, Any]:
    """批量运行并生成报告"""
    from app.report_gen import generate_batch_report

    results: List[Dict[str, Any]] = []

    if mode == "parallel":
        sem = get_parallel_semaphore()

        async def run_one(item):
            async with sem:
                g = normalize_group(item.get("group", group))
                name = item["name"]
                cfg = db.get_script_config(g, name)
                return await run_script_async(g, name, cfg)

        results = await asyncio.gather(*[run_one(i) for i in items])
    else:
        for item in items:
            g = normalize_group(item.get("group", group))
            name = item["name"]
            cfg = db.get_script_config(g, name)
            r = await run_script_async(g, name, cfg)
            results.append(r)
            if interval_sec > 0:
                await asyncio.sleep(interval_sec)

    report_info = generate_batch_report(normalize_group(group), results)
    return {"results": results, "report": report_info}
