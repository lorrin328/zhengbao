"""预录投保单 Excel → SQLite 导入管道。

数据源为「预录终版 (1).xlsx」的「终版」sheet，以投保单号为主键。
预录保费取「期交保费」列，与业务报表 qijiao_fen 口径一致（元 = 分 / 100）。
"""
import json
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional

from openpyxl import load_workbook

from ..config import EXCEL_DIR, STATIC_DIR
from ..db.connection import db_session

SHEET_NAME = "终版"
COLS = ["apply_no", "branch", "broker_company", "project_name", "sale_org",
        "product_name", "pay_mode", "status", "apply_date",
        "qijiao_fen", "first_premium_fen", "scale_premium_fen", "source_file"]

# 销售机构 → (分公司, 证券公司, 项目名)，与业务报表 project_name 对齐
SALE_ORG_MAP = {
    "广州中信证券": ("广东", "中信证券", "广州中信"),
    "东莞中信证券": ("广东", "中信证券", "东莞中信"),
    "广州广发证券": ("广东", "广发证券", "广州广发"),
    "东莞广发证券": ("广东", "广发证券", "广州广发"),
    "山东中信证券": ("山东", "中信证券", "山东中信"),
    "浙江中信证券": ("浙江", "中信证券", "浙江中信"),
    "北京证券项目": ("北京", "中信证券", "北京中信"),
    "北京中信证券": ("北京", "中信证券", "北京中信"),
    "北京银河证券": ("北京", "银河证券", "北京银河"),
}


def _text(v) -> str:
    return "" if v is None else str(v).strip()


def _fen(v) -> int:
    try:
        return int(round(float(v or 0) * 100))
    except (TypeError, ValueError):
        return 0


def _iso(v) -> str:
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    return _text(v)[:10]


def parse_prerecord(path: str = "", source_name: str = "") -> List[Dict]:
    """解析「终版」sheet，返回标准预录行列表。"""
    p = Path(path) if path else max(EXCEL_DIR.glob("预录终版*.xlsx"), key=lambda x: x.stat().st_mtime)
    src = source_name or p.name
    wb = load_workbook(str(p), data_only=True, read_only=True)
    ws = wb[SHEET_NAME] if SHEET_NAME in wb.sheetnames else wb[wb.sheetnames[0]]
    it = ws.iter_rows(values_only=True)
    hdr = [_text(x) for x in next(it)]
    idx = {h: i for i, h in enumerate(hdr)}
    required = ["投保单号", "分公司", "证券公司", "销售机构", "期交保费"]
    for k in required:
        if k not in idx:
            raise ValueError(f"预录表缺少列：{k}")

    out = []
    for r in it:
        apply_no = _text(r[idx["投保单号"]]) if idx["投保单号"] < len(r) else ""
        if not apply_no:
            continue
        sale_org = _text(r[idx["销售机构"]])
        branch = _text(r[idx["分公司"]]).replace("分公司", "")
        broker = _text(r[idx["证券公司"]])
        project = ""
        mapped = SALE_ORG_MAP.get(sale_org)
        if mapped:
            branch, broker, project = mapped
        out.append({
            "apply_no": apply_no,
            "branch": branch,
            "broker_company": broker,
            "project_name": project,
            "sale_org": sale_org,
            "product_name": _text(r[idx["产品名称"]]),
            "pay_mode": _text(r[idx["缴费方式"]]),
            "status": _text(r[idx["投保单状态"]]),
            "apply_date": _iso(r[idx["投保日期"]]),
            "qijiao_fen": _fen(r[idx["期交保费"]]),
            "first_premium_fen": _fen(r[idx["首缴保费"]]),
            "scale_premium_fen": _fen(r[idx["规模保费"]]),
            "source_file": src,
        })
    wb.close()
    return out


def import_prerecord(path: str = "", source_name: str = "") -> List[Dict]:
    """覆盖导入预录表并同步刷新随包种子 JSON。"""
    rows = parse_prerecord(path, source_name)
    with db_session() as conn:
        conn.execute("DELETE FROM raw_prerecord")
        conn.executemany(
            "INSERT INTO raw_prerecord (" + ",".join(COLS) + ") VALUES (" +
            ",".join("?" for _ in COLS) + ")",
            [[r[c] for c in COLS] for r in rows],
        )
        conn.commit()
    seed = STATIC_DIR.parent / "data" / "prerecord_seed.json"
    seed.write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return rows
