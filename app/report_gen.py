import os
from datetime import datetime
from html import escape
from typing import List, Dict, Any

from app.paths import REPORTS_DIR
from app import db


def generate_batch_report(group: str, results: List[Dict[str, Any]]) -> Dict[str, Any]:
    total = len(results)
    passed = sum(1 for r in results if r.get("status") == "成功")
    failed = total - passed
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_name = f"report_{ts}.html"

    if group == "根目录":
        report_dir = REPORTS_DIR
    else:
        report_dir = os.path.join(REPORTS_DIR, group)
    os.makedirs(report_dir, exist_ok=True)
    report_path = os.path.join(report_dir, report_name)

    rows_html = ""
    for i, r in enumerate(results, 1):
        st = r.get("status", "失败")
        badge = "success" if st == "成功" else "danger" if st == "失败" else "warning"
        err = escape(r.get("error_message") or "-")
        cfg = escape(r.get("config_file") or "无")
        dur = r.get("duration_sec", 0)
        rows_html += f"""
        <tr>
            <td>{i}</td>
            <td>{escape(r.get('name', ''))}</td>
            <td><span class="badge bg-{badge}">{escape(st)}</span></td>
            <td>{cfg}</td>
            <td>{dur}s</td>
            <td class="text-danger small">{err}</td>
        </tr>
        """

    pass_rate = round(passed / total * 100, 1) if total else 0
    created = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>测试报告 - {escape(group)} - {created}</title>
<style>
  body {{ font-family: "Segoe UI", "Microsoft YaHei", sans-serif; margin: 0; background: #f0f4f8; color: #1e293b; }}
  .wrap {{ max-width: 1100px; margin: 0 auto; padding: 2rem; }}
  h1 {{ margin: 0 0 0.5rem; font-size: 1.75rem; }}
  .meta {{ color: #64748b; margin-bottom: 2rem; }}
  .cards {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 1rem; margin-bottom: 2rem; }}
  .card {{ background: #fff; border-radius: 12px; padding: 1.25rem; box-shadow: 0 1px 3px rgba(0,0,0,.08); }}
  .card h3 {{ margin: 0; font-size: 2rem; }}
  .card p {{ margin: 0.25rem 0 0; color: #64748b; font-size: 0.9rem; }}
  .card.total h3 {{ color: #3b82f6; }}
  .card.pass h3 {{ color: #22c55e; }}
  .card.fail h3 {{ color: #ef4444; }}
  .card.rate h3 {{ color: #8b5cf6; }}
  table {{ width: 100%; border-collapse: collapse; background: #fff; border-radius: 12px; overflow: hidden; box-shadow: 0 1px 3px rgba(0,0,0,.08); }}
  th, td {{ padding: 0.75rem 1rem; text-align: left; border-bottom: 1px solid #e2e8f0; }}
  th {{ background: #f8fafc; font-weight: 600; }}
  .badge {{ padding: 0.25rem 0.6rem; border-radius: 6px; color: #fff; font-size: 0.85rem; }}
  .bg-success {{ background: #22c55e; }}
  .bg-danger {{ background: #ef4444; }}
  .bg-warning {{ background: #f59e0b; }}
</style>
</head>
<body>
<div class="wrap">
  <h1>批量测试报告</h1>
  <p class="meta">分组：{escape(group)} · 生成时间：{created}</p>
  <div class="cards">
    <div class="card total"><h3>{total}</h3><p>总计</p></div>
    <div class="card pass"><h3>{passed}</h3><p>成功</p></div>
    <div class="card fail"><h3>{failed}</h3><p>失败</p></div>
    <div class="card rate"><h3>{pass_rate}%</h3><p>通过率</p></div>
  </div>
  <table>
    <thead>
      <tr><th>#</th><th>脚本</th><th>结果</th><th>配置</th><th>耗时</th><th>失败原因</th></tr>
    </thead>
    <tbody>{rows_html}</tbody>
  </table>
</div>
</body>
</html>
"""

    with open(report_path, "w", encoding="utf-8") as f:
        f.write(html)

    rid = db.save_test_report(group, report_name, report_path, total, passed, failed)
    rel = report_name if group == "根目录" else f"{group}/{report_name}"

    return {
        "id": rid,
        "report_name": report_name,
        "report_path": report_path,
        "report_url": f"/reports/view?group={group}&file={rel}",
        "total": total,
        "passed": passed,
        "failed": failed,
    }
