# 自动化测试管理面板 — 主入口
from fastapi import FastAPI, Request, Body, HTTPException, UploadFile, File, Form
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import PlainTextResponse, HTMLResponse, FileResponse, StreamingResponse, JSONResponse
import os
import shutil
import asyncio
import json
import zipfile
import io
import sys
from datetime import datetime
from typing import List, Optional

from app.paths import BASE_DIR, LOG_DIR, CONFIG_DIR, REPORTS_DIR, ROOT_DIR
from app import db
from app.runner import (
    normalize_group,
    sanitize_path,
    run_script_async,
    run_batch,
)
from app.db import init_db, get_script_status, list_configs_files

app = FastAPI(title="自动化测试管理面板")
app.mount("/static", StaticFiles(directory=os.path.join(ROOT_DIR, "static")), name="static")
templates = Jinja2Templates(directory=os.path.join(ROOT_DIR, "templates"))

ADMIN_PWD_FILE = os.path.join(ROOT_DIR, "admin_password.json")
DEFAULT_PASSWORD = "xiaoxin111111"
AUDIT_LOG_FILE = os.path.join(ROOT_DIR, "audit_logs.json")
ADMIN_PASSWORD = ""


def load_admin_password():
    try:
        with open(ADMIN_PWD_FILE, "r", encoding="utf-8") as f:
            return json.load(f).get("password", DEFAULT_PASSWORD)
    except Exception:
        return DEFAULT_PASSWORD


def save_admin_password(pwd):
    with open(ADMIN_PWD_FILE, "w", encoding="utf-8") as f:
        json.dump({"password": pwd}, f)


def verify_admin(password: str) -> bool:
    return password == ADMIN_PASSWORD


def list_groups() -> List[str]:
    groups = []
    for entry in os.scandir(BASE_DIR):
        if entry.is_dir() and entry.name not in ["__pycache__"]:
            groups.append(entry.name)
    return sorted(groups, key=str.lower)


def list_scripts_in_group(group: str) -> List[dict]:
    current_group = normalize_group(group)
    if current_group == "根目录":
        target_path = BASE_DIR
    else:
        target_path = sanitize_path(BASE_DIR, current_group)
        os.makedirs(target_path, exist_ok=True)

    configs = db.list_configs_files()
    group_cfg = db.get_group_config(current_group)
    script_cfgs = db.get_group_script_configs(current_group)
    scripts = []
    files = [
        e
        for e in os.scandir(target_path)
        if e.is_file() and e.name not in [".DS_Store", "Thumbs.db"]
    ]
    files.sort(key=lambda x: x.name.lower())

    for entry in files:
        ext = os.path.splitext(entry.name)[1].lower()
        script_type = "Python" if ext == ".py" else "Shell" if ext == ".sh" else "其他"
        status_info = get_script_status(current_group, entry.name)
        cfg = script_cfgs.get(entry.name) or group_cfg or ""

        scripts.append(
            {
                "name": entry.name,
                "type": script_type,
                "group": current_group,
                "path": entry.path,
                "status": status_info["status"],
                "run_time": status_info["run_time"],
                "log_path": status_info.get("log_path", ""),
                "started_at": status_info.get("started_at", ""),
                "error_message": status_info.get("error_message", ""),
                "duration_sec": status_info.get("duration_sec"),
                "config_file": cfg,
            }
        )

    return scripts, configs, group_cfg


def elapsed_running(status_info: dict) -> str:
    if status_info.get("status") != "运行中":
        return ""
    started = status_info.get("started_at")
    if not started:
        return ""
    try:
        t0 = datetime.strptime(started, "%Y-%m-%d %H:%M:%S")
        sec = int((datetime.now() - t0).total_seconds())
        m, s = divmod(sec, 60)
        return f"{m}分{s}秒" if m else f"{s}秒"
    except Exception:
        return ""


# ========== 页面 ==========
@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    stats = db.get_dashboard_stats()
    return templates.TemplateResponse(
        request=request, name="index.html", context={"stats": stats}
    )


@app.get("/scripts", response_class=HTMLResponse)
async def list_scripts_page(request: Request, group: str = "/"):
    groups = list_groups()
    scripts, configs, group_cfg = list_scripts_in_group(group)
    for s in scripts:
        si = get_script_status(s["group"], s["name"])
        s["elapsed"] = elapsed_running(si)

    return templates.TemplateResponse(
        request=request,
        name="scripts.html",
        context={
            "groups": groups,
            "scripts": scripts,
            "configs": configs,
            "group_config": group_cfg or "",
            "current_group": group,
        },
    )


@app.get("/configs", response_class=HTMLResponse)
async def configs_page(request: Request):
    files = list_configs_files()
    items = []
    for f in files:
        path = os.path.join(CONFIG_DIR, f)
        size = os.path.getsize(path)
        mtime = datetime.fromtimestamp(os.path.getmtime(path)).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        items.append({"name": f, "size": size, "mtime": mtime})
    return templates.TemplateResponse(
        request=request, name="configs.html", context={"configs": items}
    )


@app.get("/logs-management", response_class=HTMLResponse)
async def logs_management(request: Request, group: str = "根目录"):
    groups = list_groups()
    current_group = normalize_group(group)
    if current_group == "根目录":
        target_log_dir = LOG_DIR
    else:
        target_log_dir = sanitize_path(LOG_DIR, current_group)
        os.makedirs(target_log_dir, exist_ok=True)

    log_dirs = []
    try:
        for entry in os.scandir(target_log_dir):
            if entry.is_dir():
                script_name = None
                for f in os.listdir(entry.path):
                    if f.endswith(".log"):
                        script_name = f.replace(".log", "")
                        break
                status = "未运行"
                if script_name:
                    stat = get_script_status(current_group, script_name)
                    status = stat.get("status", "未运行")
                log_dirs.append(
                    {
                        "path": entry.path.replace("\\", "/"),
                        "dirName": entry.name,
                        "status": status,
                        "group": current_group,
                        "scriptName": script_name or "",
                    }
                )
    except Exception:
        pass
    log_dirs.sort(key=lambda x: x["dirName"], reverse=True)

    return templates.TemplateResponse(
        request=request,
        name="logs_management.html",
        context={
            "groups": groups,
            "current_group": current_group,
            "log_dirs": log_dirs,
        },
    )


@app.get("/scripts/upload", response_class=HTMLResponse)
async def upload_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="upload.html",
        context={"groups": list_groups()},
    )


@app.get("/editor", response_class=HTMLResponse)
async def editor(request: Request):
    return templates.TemplateResponse(request=request, name="editor.html")


@app.get("/reports", response_class=HTMLResponse)
async def reports_page(request: Request, group: str = "/"):
    groups = list_groups()
    current = normalize_group(group)
    reports = db.list_test_reports(current)
    return templates.TemplateResponse(
        request=request,
        name="reports.html",
        context={
            "groups": groups,
            "current_group": group,
            "reports": reports,
        },
    )


@app.get("/reports/view", response_class=HTMLResponse)
async def view_report(group: str, file: str):
    g = normalize_group(group)
    if g == "根目录":
        path = sanitize_path(REPORTS_DIR, os.path.basename(file))
    else:
        path = sanitize_path(REPORTS_DIR, g, os.path.basename(file.split("/")[-1]))
    if not os.path.isfile(path):
        raise HTTPException(404, "报告不存在")
    with open(path, "r", encoding="utf-8") as f:
        return HTMLResponse(f.read())


@app.get("/settings", response_class=HTMLResponse)
async def settings(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="settings.html",
        context={
            "script_dir": BASE_DIR,
            "log_dir": LOG_DIR,
            "config_dir": CONFIG_DIR,
        },
    )


@app.get("/help", response_class=HTMLResponse)
async def help_page(request: Request):
    return templates.TemplateResponse(request=request, name="help.html")


@app.get("/audit-logs", response_class=HTMLResponse)
async def audit_logs_page(
    request: Request, start: str = None, end: str = None, keyword: str = None
):
    logs = get_audit_logs(start, end, keyword)
    return templates.TemplateResponse(
        request=request,
        name="audit_logs.html",
        context={"logs": logs, "start": start or "", "end": end or "", "keyword": keyword or ""},
    )


# 移除定时任务：重定向到脚本管理
@app.get("/tasks")
async def tasks_removed():
    from fastapi.responses import RedirectResponse
    return RedirectResponse(url="/scripts", status_code=302)


@app.get("/logs")
async def logs_removed():
    from fastapi.responses import RedirectResponse
    return RedirectResponse(url="/logs-management", status_code=302)


# ========== 配置 API ==========
@app.get("/api/configs")
async def api_list_configs():
    return {"configs": list_configs_files()}


@app.get("/api/config-content")
async def api_config_content(name: str):
    path = sanitize_path(CONFIG_DIR, os.path.basename(name))
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return PlainTextResponse(f.read())


@app.post("/api/configs")
async def api_create_config(data: dict = Body(...)):
    name = os.path.basename(data.get("name", "").strip())
    content = data.get("content", "")
    if not name:
        return PlainTextResponse("❌ 文件名不能为空", status_code=400)
    path = sanitize_path(CONFIG_DIR, name)
    if os.path.exists(path):
        return PlainTextResponse("❌ 文件已存在", status_code=400)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    return PlainTextResponse("✅ 创建成功")


@app.put("/api/configs")
async def api_update_config(data: dict = Body(...)):
    name = os.path.basename(data.get("name", "").strip())
    content = data.get("content", "")
    path = sanitize_path(CONFIG_DIR, name)
    if not os.path.isfile(path):
        return PlainTextResponse("❌ 文件不存在", status_code=404)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    return PlainTextResponse("✅ 保存成功")


@app.post("/api/configs/delete")
async def api_delete_config(data: dict = Body(...)):
    name = os.path.basename(data.get("name", "").strip())
    path = sanitize_path(CONFIG_DIR, name)
    if os.path.isfile(path):
        os.remove(path)
    return PlainTextResponse("✅ 已删除")


@app.post("/api/bind-group-config")
async def api_bind_group_config(data: dict = Body(...)):
    group = normalize_group(data.get("group", "/"))
    config_file = data.get("config_file", "").strip()
    if config_file:
        config_file = os.path.basename(config_file)
    scripts, _, _ = list_scripts_in_group(group if group != "根目录" else "/")
    names = [s["name"] for s in scripts]
    config_file = config_file if config_file else None
    db.bind_group_config_to_all_scripts(group, config_file, names)
    return PlainTextResponse("✅ 分组配置已更新")


@app.post("/api/bind-script-config")
async def api_bind_script_config(data: dict = Body(...)):
    group = normalize_group(data.get("group", "/"))
    name = data.get("name", "")
    config_file = data.get("config_file", "").strip()
    if config_file:
        config_file = os.path.basename(config_file)
        db.set_script_config(group, name, config_file)
    else:
        db.set_script_config(group, name, None)
    return JSONResponse({"ok": True})


@app.get("/api/scripts-status")
async def api_scripts_status(group: str):
    scripts, _, _ = list_scripts_in_group(group)
    out = []
    for s in scripts:
        si = get_script_status(s["group"], s["name"])
        out.append(
            {
                "name": s["name"],
                "status": si["status"],
                "run_time": si.get("run_time", ""),
                "error_message": si.get("error_message", ""),
                "elapsed": elapsed_running(si),
                "duration_sec": si.get("duration_sec"),
            }
        )
    return out


# ========== 运行 API ==========
@app.get("/api/run-script")
async def api_run_script(group: str, name: str):
    norm_group = normalize_group(group)
    if norm_group == "根目录":
        script_path = sanitize_path(BASE_DIR, name)
    else:
        script_path = sanitize_path(BASE_DIR, norm_group, name)
    if not os.path.isfile(script_path):
        raise HTTPException(404, f"脚本 {name} 不存在")
    asyncio.create_task(run_script_async(norm_group, name))
    return PlainTextResponse(f"✅ 脚本 {name} 已提交运行！")


@app.post("/api/batch-run-scripts")
async def api_batch_run_scripts(data: dict = Body(...)):
    group = normalize_group(data.get("group", "/"))
    mode = data.get("mode", "sequential")
    interval = float(data.get("interval", 0))
    scripts = data.get("scripts")
    if not scripts:
        scripts_list, _, _ = list_scripts_in_group(
            group if group != "根目录" else "/"
        )
        scripts = [{"group": group, "name": s["name"]} for s in scripts_list]
    if not scripts:
        return PlainTextResponse("❌ 当前分组没有可运行的脚本", status_code=400)
    if mode not in ("parallel", "sequential"):
        mode = "sequential"

    async def job():
        await run_batch(scripts, mode, interval, group)

    asyncio.create_task(job())
    label = "并行" if mode == "parallel" else f"顺序(间隔{interval}秒)"
    return PlainTextResponse(
        f"✅ 已提交批量运行（{label}），共 {len(scripts)} 个脚本。完成后可在测试报告查看结果。"
    )


# ========== 脚本 CRUD ==========
@app.get("/api/load-script")
async def load_script(group: str, name: str):
    norm_group = normalize_group(group)
    if norm_group == "根目录":
        path = sanitize_path(BASE_DIR, name)
    else:
        path = sanitize_path(BASE_DIR, norm_group, name)
    with open(path, "r", encoding="utf-8") as f:
        return PlainTextResponse(f.read())


@app.post("/api/save-editor-script")
async def save_editor_script(data: dict = Body(...)):
    name = data.get("name", "").strip()
    mode = data.get("mode", "python")
    code = data.get("code", "")
    original = data.get("original", "")
    group = data.get("group", "/")
    if not name:
        return PlainTextResponse("❌ 脚本名称不能为空", status_code=400)
    norm_group = normalize_group(group)
    ext = ".py" if mode == "python" else ".sh"
    new_filename = f"{name}{ext}" if not name.endswith((".py", ".sh")) else name
    if norm_group == "根目录":
        target_dir = BASE_DIR
    else:
        target_dir = sanitize_path(BASE_DIR, norm_group)
        os.makedirs(target_dir, exist_ok=True)
    if original:
        old_path = sanitize_path(target_dir, original)
        if os.path.exists(old_path):
            os.remove(old_path)
    new_path = sanitize_path(target_dir, new_filename)
    with open(new_path, "w", encoding="utf-8") as f:
        f.write(code)
    return PlainTextResponse("✅ 保存成功")


@app.get("/api/create-group")
async def create_group(name: str):
    if not name or name in ["__pycache__", "根目录"]:
        return PlainTextResponse("❌ 无效的分组名称", status_code=400)
    os.makedirs(sanitize_path(BASE_DIR, name), exist_ok=True)
    return PlainTextResponse("✅ 创建成功")


@app.post("/api/upload-script")
async def upload_script(
    file: UploadFile = File(...),
    group: str = Form("/"),
    script_type: str = Form("python"),
    rename: str = Form(""),
):
    norm_group = normalize_group(group)
    orig = file.filename or "script"
    base = rename.strip() or os.path.splitext(orig)[0]
    ext = ".py" if script_type == "python" else ".sh"
    if not base.endswith((".py", ".sh")):
        filename = base + ext
    else:
        filename = base
    if norm_group == "根目录":
        target_dir = BASE_DIR
    else:
        target_dir = sanitize_path(BASE_DIR, norm_group)
        os.makedirs(target_dir, exist_ok=True)
    dest = sanitize_path(target_dir, filename)
    content = await file.read()
    with open(dest, "wb") as f:
        f.write(content)
    return PlainTextResponse(f"✅ 已上传到 {norm_group}/{filename}")


@app.post("/api/copy-script")
async def copy_script(data: dict = Body(...)):
    from_group = normalize_group(data.get("fromGroup", "/"))
    filename = data.get("filename", "")
    to_group = normalize_group(data.get("toGroup", "/"))
    if from_group == "根目录":
        src = sanitize_path(BASE_DIR, filename)
    else:
        src = sanitize_path(BASE_DIR, from_group, filename)
    if not os.path.isfile(src):
        return PlainTextResponse("❌ 源文件不存在", status_code=400)
    if to_group == "根目录":
        dst_dir = BASE_DIR
    else:
        dst_dir = sanitize_path(BASE_DIR, to_group)
        os.makedirs(dst_dir, exist_ok=True)
    shutil.copy2(src, dst_dir)
    return PlainTextResponse("✅ 复制成功")


@app.post("/api/delete-script")
async def delete_script(data: dict = Body(...)):
    group = normalize_group(data.get("group", "/"))
    filename = data.get("filename", "")
    if group == "根目录":
        path = sanitize_path(BASE_DIR, filename)
    else:
        path = sanitize_path(BASE_DIR, group, filename)
    if os.path.isfile(path):
        os.remove(path)
    return PlainTextResponse("✅ 删除成功")


@app.post("/api/batch-delete-scripts")
async def batch_delete_scripts(data: dict = Body(...)):
    for item in data.get("scripts", []):
        try:
            g = normalize_group(item.get("group"))
            name = item.get("name")
            if g == "根目录":
                p = sanitize_path(BASE_DIR, name)
            else:
                p = sanitize_path(BASE_DIR, g, name)
            if os.path.isfile(p):
                os.remove(p)
        except Exception:
            pass
    return PlainTextResponse("✅ 删除完成")


@app.post("/api/batch-copy-scripts")
async def batch_copy_scripts(data: dict = Body(...)):
    to_group = normalize_group(data.get("toGroup", "/"))
    for item in data.get("scripts", []):
        try:
            from_g = normalize_group(item.get("group"))
            name = item.get("name")
            if from_g == "根目录":
                src = sanitize_path(BASE_DIR, name)
            else:
                src = sanitize_path(BASE_DIR, from_g, name)
            if to_group == "根目录":
                dst_dir = BASE_DIR
            else:
                dst_dir = sanitize_path(BASE_DIR, to_group)
                os.makedirs(dst_dir, exist_ok=True)
            if os.path.isfile(src):
                shutil.copy2(src, dst_dir)
        except Exception:
            pass
    return PlainTextResponse("✅ 批量复制完成")


# ========== 日志 API ==========
@app.get("/api/view-log")
async def view_log(file_path: str):
    with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
        return PlainTextResponse(f.read())


@app.post("/api/delete-log")
async def delete_log(data: dict = Body(...)):
    target_path = data.get("path", "")
    if not target_path or not os.path.exists(target_path):
        return PlainTextResponse("❌ 路径不存在", status_code=404)
    if os.path.isdir(target_path):
        shutil.rmtree(target_path)
    else:
        os.remove(target_path)
    return PlainTextResponse("✅ 删除成功")


@app.get("/api/script-log-content")
async def script_log_content(group: str, name: str):
    norm_group = normalize_group(group)
    stat = get_script_status(norm_group, name)
    log_path = stat.get("log_path", "")
    if not log_path:
        return PlainTextResponse("暂无日志")
    log_file = os.path.join(log_path, f"{name}.log")
    if not os.path.exists(log_file):
        return PlainTextResponse("日志生成中...")
    with open(log_file, "r", encoding="utf-8", errors="ignore") as f:
        return PlainTextResponse(f.read())


@app.get("/api/download-script-log")
async def download_script_log(group: str, name: str):
    norm_group = normalize_group(group)
    stat = get_script_status(norm_group, name)
    log_path = stat.get("log_path", "")
    if not log_path:
        return PlainTextResponse("暂无日志", status_code=404)
    log_file = os.path.join(log_path, f"{name}.log")
    return FileResponse(log_file, filename=f"{name}.log")


@app.get("/api/log-directory-files")
async def log_directory_files(path: str):
    files = []
    try:
        for e in os.scandir(path):
            if e.is_file() and e.name.endswith((".log", ".txt")):
                files.append({"name": e.name, "path": e.path.replace("\\", "/")})
    except Exception:
        pass
    return files


@app.get("/api/download-log-zip")
async def download_log_zip(path: str):
    if not os.path.isdir(path):
        return PlainTextResponse("目录不存在", status_code=404)
    mem_zip = io.BytesIO()
    dir_name = os.path.basename(path)
    with zipfile.ZipFile(mem_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, _, filenames in os.walk(path):
            for f in filenames:
                fp = os.path.join(root, f)
                zf.write(fp, os.path.join(dir_name, os.path.relpath(fp, path)))
    mem_zip.seek(0)
    return StreamingResponse(
        mem_zip,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename={dir_name}.zip"},
    )


@app.get("/api/download-single-log")
async def download_single_log(path: str):
    return FileResponse(path, filename=os.path.basename(path))


@app.post("/api/batch-delete-logs")
async def batch_delete_logs(data: dict = Body(...)):
    for p in data.get("paths", []):
        try:
            if os.path.isdir(p):
                shutil.rmtree(p)
        except Exception:
            pass
    return PlainTextResponse("已删除")


@app.post("/api/batch-download-logs-zip")
async def batch_download_logs_zip(data: dict = Body(...)):
    paths = data.get("paths", [])
    mem_zip = io.BytesIO()
    with zipfile.ZipFile(mem_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in paths:
            if not os.path.isdir(path):
                continue
            folder_name = os.path.basename(path)
            for root, _, files in os.walk(path):
                for f in files:
                    full = os.path.join(root, f)
                    zf.write(full, os.path.join(folder_name, os.path.relpath(full, path)))
    mem_zip.seek(0)
    return StreamingResponse(
        mem_zip,
        media_type="application/zip",
        headers={"Content-Disposition": "attachment; filename=batch_logs.zip"},
    )


# ========== 管理 / 备份 ==========
@app.post("/api/delete-group")
async def delete_group(data: dict = Body(...)):
    group = data.get("group", "").strip()
    password = data.get("password", "").strip()
    if not verify_admin(password):
        return PlainTextResponse("❌ 管理员密码错误", status_code=403)
    if not group or group in ["/", "根目录"]:
        return PlainTextResponse("❌ 不能删除根目录", status_code=400)
    group_path = sanitize_path(BASE_DIR, group)
    if os.path.isdir(group_path):
        shutil.rmtree(group_path)
    try:
        lg = sanitize_path(LOG_DIR, group)
        if os.path.isdir(lg):
            shutil.rmtree(lg)
    except Exception:
        pass
    try:
        rg = sanitize_path(REPORTS_DIR, group)
        if os.path.isdir(rg):
            shutil.rmtree(rg)
    except Exception:
        pass
    return PlainTextResponse(f"✅ 分组【{group}】已删除")


@app.post("/api/update-admin-password")
async def update_admin_password(data: dict = Body(...)):
    global ADMIN_PASSWORD
    if data.get("reset"):
        ADMIN_PASSWORD = DEFAULT_PASSWORD
        save_admin_password(ADMIN_PASSWORD)
        return PlainTextResponse("✅ 已重置为默认密码")
    if data.get("old_password", "").strip() != ADMIN_PASSWORD:
        return PlainTextResponse("❌ 原密码错误", status_code=403)
    new_pwd = data.get("new_password", "").strip()
    if len(new_pwd) < 6:
        return PlainTextResponse("❌ 新密码至少6位", status_code=400)
    ADMIN_PASSWORD = new_pwd
    save_admin_password(ADMIN_PASSWORD)
    return PlainTextResponse("✅ 密码修改成功")


@app.post("/api/backup-scripts")
async def backup_scripts(data: dict = Body(...)):
    if not verify_admin(data.get("password", "").strip()):
        return PlainTextResponse("❌ 密码错误", status_code=403)
    mem_zip = io.BytesIO()
    with zipfile.ZipFile(mem_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, _, files in os.walk(BASE_DIR):
            if "__pycache__" in root:
                continue
            for f in files:
                if f.endswith((".py", ".sh")):
                    full = os.path.join(root, f)
                    arc = os.path.relpath(full, BASE_DIR)
                    zf.write(full, os.path.join("scripts", arc))
    mem_zip.seek(0)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    return StreamingResponse(
        mem_zip,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename=scripts_backup_{ts}.zip"},
    )


def write_audit_log(ip: str, event: str):
    log = {"time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "ip": ip, "event": event}
    try:
        with open(AUDIT_LOG_FILE, "r", encoding="utf-8") as f:
            logs = json.load(f)
    except Exception:
        logs = []
    logs.append(log)
    with open(AUDIT_LOG_FILE, "w", encoding="utf-8") as f:
        json.dump(logs, f, ensure_ascii=False, indent=2)


def get_audit_logs(start_date=None, end_date=None, keyword=None):
    try:
        with open(AUDIT_LOG_FILE, "r", encoding="utf-8") as f:
            logs = json.load(f)
    except Exception:
        logs = []
    filtered = []
    for log in logs:
        t = log.get("time", "")
        if start_date and t < start_date:
            continue
        if end_date and t > end_date + " 23:59:59":
            continue
        if keyword and keyword not in log.get("ip", "") and keyword not in log.get("event", ""):
            continue
        filtered.append(log)
    filtered.sort(key=lambda x: x.get("time", ""), reverse=True)
    return filtered


@app.middleware("http")
async def audit_middleware(request: Request, call_next):
    try:
        path = request.url.path
        ip = request.client.host if request.client else "unknown"
        if path in ["/", "/scripts", "/configs", "/logs-management", "/reports", "/settings"]:
            write_audit_log(ip, f"访问页面 [{path}]")
    except Exception:
        pass
    return await call_next(request)


@app.on_event("startup")
def on_startup():
    global ADMIN_PASSWORD
    ADMIN_PASSWORD = load_admin_password()
    init_db()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
