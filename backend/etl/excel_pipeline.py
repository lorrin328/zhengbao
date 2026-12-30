"""Excel → 校验 → 派生 → SQLite 导入管道。

支持两类固定表头原始表（业务报表、人力报表）及可选费用表。
业务报表按行指纹去重追加；人力报表按 (统计月, 人员代码, 机构, 序列, 部组) 整月覆盖。
"""
import hashlib
import re
from datetime import date, datetime
from typing import Dict, List, Optional

from openpyxl import load_workbook
from openpyxl.utils.datetime import from_excel

from ..config import RESOURCE_PRODUCT_KEYWORDS, WAN_TO_FEN
from ..db.connection import db_session
from ..validators.checks import (
    BUSINESS_HEADERS, HR_HEADERS, is_subtotal, to_fen, to_float, to_int,
    to_text, validate_expense_headers, validate_headers,
)

# ============ 派生维度映射 ============

CITY_BY_BRANCH = {
    "广东": ["广州", "东莞", "中山", "佛山", "珠海", "汕头", "江门", "惠州",
             "肇庆", "清远", "韶关", "湛江", "茂名", "梅州", "汕尾", "河源",
             "阳江", "云浮", "揭阳", "潮州", "深圳"],
    "山东": ["青岛", "济南", "烟台", "淄博", "潍坊", "威海", "日照", "莱州",
             "滨州", "东营", "邹城", "聊城", "胶州", "济宁", "城阳", "枣庄",
             "泰安", "德州", "龙口", "平度", "荣成", "莱芜", "即墨", "邹平",
             "临沂", "青州", "诸城", "寿光", "招远", "蓬莱", "文登", "乳山",
             "昌邑", "高密", "安丘", "惠民", "阳信", "无棣", "沾化", "垦利",
             "利津", "广饶", "桓台", "高青", "沂源", "章丘", "平阴", "济阳",
             "商河", "宁阳", "肥城", "新泰", "曲阜", "兖州", "滕州", "微山",
             "鱼台", "金乡", "嘉祥", "汶上", "泗水", "梁山", "郓城", "曹县",
             "定陶", "单县", "成武", "巨野", "东明", "鄄城", "龙口"],
    "浙江": ["杭州", "宁波", "嘉兴", "绍兴", "温州", "金华", "台州", "湖州",
             "衢州", "丽水", "舟山", "上虞", "浦江", "嘉善", "嵊州", "长兴",
             "东阳", "桐乡", "诸暨", "余姚", "海宁", "桐庐", "义乌", "海盐",
             "永康", "乐清", "温岭", "平湖", "慈溪", "奉化", "宁海", "象山",
             "瑞安", "永嘉", "平阳", "苍南", "文成", "泰顺", "武义", "兰溪",
             "磐安", "江山", "常山", "开化", "龙游", "德清", "安吉", "临安",
             "富阳", "建德", "淳安", "新昌", "天台", "仙居", "临海", "玉环",
             "三门", "缙云", "青田", "松阳", "遂昌", "云和", "龙泉", "庆元",
             "景宁", "岱山", "嵊泗"],
    "北京": ["北京"],
    "深圳": ["深圳"],
}
ALL_CITIES = sorted({c for cities in CITY_BY_BRANCH.values() for c in cities}, key=len, reverse=True)


def parse_excel_date(value) -> Optional[str]:
    """Excel 日期序列 / datetime / 文本 → YYYY-MM-DD。"""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    try:
        num = float(value)
        if 20000 < num < 80000:
            dt = from_excel(num)
            return dt.strftime("%Y-%m-%d") if isinstance(dt, datetime) else dt.isoformat()
    except (TypeError, ValueError):
        pass
    s = to_text(value)
    m = re.search(r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})", s)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return None


def parse_broker(outlet: str) -> str:
    if "广发" in outlet:
        return "广发证券"
    if "中信" in outlet:
        return "中信证券"
    if "银河" in outlet:
        return "银河证券"
    return "其他"


def parse_city(outlet: str, branch: str) -> str:
    """剥离公司前缀后按位置感知匹配城市，避免「广州中山三路」误判为中山。"""
    body = outlet
    m = re.search(r"公司", outlet)
    if m and m.end() < len(outlet):
        body = outlet[m.end():]
    candidates = CITY_BY_BRANCH.get(branch, ALL_CITIES)
    hits = []
    for city in candidates:
        pos = body.find(city)
        if pos >= 0:
            hits.append((pos, -len(city), city))
    if hits:
        hits.sort()
        return hits[0][2]
    # 跨分公司兜底（如网点名含异地城市）
    for city in ALL_CITIES:
        if city in body:
            return city
    return ""


def parse_project(branch: str, broker: str, city: str) -> str:
    """对齐展现表头 8 个项目名称。"""
    if branch == "广东":
        if broker == "广发证券":
            return "东莞广发" if city == "东莞" else "广州广发"
        if broker == "中信证券":
            return "东莞中信" if city == "东莞" else "广州中信"
    mapping = {
        ("山东", "中信证券"): "山东中信",
        ("浙江", "中信证券"): "浙江中信",
        ("北京", "中信证券"): "北京中信",
        ("北京", "银河证券"): "北京银河",
    }
    return mapping.get((branch, broker), "其他")


def parse_product_kind(design: str) -> str:
    return "分红型" if to_text(design) == "分红" else "固收型"


def parse_product_category(name: str, raw_type: str) -> str:
    n = to_text(name)
    if "养老年金" in n:
        return "养老年金"
    if "年金" in n:
        return "年金"
    if "两全" in n:
        return "两全"
    if "重大疾病" in n or "医疗" in n or "健康" in n:
        return "健康"
    if "意外" in n:
        return "意外"
    if "终身寿" in n or "寿险" in n:
        return "终身寿"
    t = to_text(raw_type)
    return {
        "寿险": "终身寿", "年金": "年金", "长期重疾": "健康",
        "短期险": "健康", "长期意外": "意外",
    }.get(t, "其他")


def parse_product_value_type(name: str) -> str:
    return "资源型" if any(k in to_text(name) for k in RESOURCE_PRODUCT_KEYWORDS) else "价值型"


def parse_pay_bucket(pay_years: int, pay_mode: str) -> str:
    if to_text(pay_mode) == "趸交" or pay_years == 0:
        return "趸交"
    return {
        3: "3年", 5: "5年", 6: "6年", 10: "10年",
    }.get(pay_years, "15年及以上" if pay_years >= 15 else "其他")


def _read_sheet_rows(path: str, header_row: int, start_row: int, expected: List[str], label: str):
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb.active
        rows = list(ws.iter_rows(min_row=1, values_only=True))
    finally:
        wb.close()
    if len(rows) < header_row:
        raise ValueError(f"{label}为空或表头缺失")
    headers = rows[header_row - 1]
    validate_headers(headers, expected, label)
    idx = {str(h).strip(): i for i, h in enumerate(headers) if h is not None}
    out = []
    for r in rows[start_row - 1:]:
        if not any(v is not None and str(v).strip() != "" for v in r):
            continue
        out.append({h: (r[i] if i < len(r) else None) for h, i in idx.items()})
    return out


def _transform_business(row: Dict, import_id: int, catalog: Optional[Dict] = None) -> Optional[Dict]:
    policy_no = to_text(row.get("投保单号"))
    if not policy_no:
        return None
    book_date = parse_excel_date(row.get("入账时间")) or parse_excel_date(row.get("年月日"))
    if not book_date:
        return None
    y, m, _ = book_date.split("-")
    y, m = int(y), int(m)
    q = (m - 1) // 3 + 1
    branch = to_text(row.get("销售机构名称"))
    outlet = to_text(row.get("证券方营业网点名称"))
    broker = parse_broker(outlet)
    city = parse_city(outlet, branch)
    project = parse_project(branch, broker, city)
    pay_years = to_int(row.get("缴费年限"), -1)
    pay_mode = to_text(row.get("当前缴别"))
    product_name = to_text(row.get("产品名称"))
    product_code = to_text(row.get("产品代码"))
    from .product_catalog import classify_product
    kind, category, value_type = classify_product(
        product_name, to_text(row.get("产品设计分类")), to_text(row.get("产品类型")), catalog)

    d = {
        "import_id": import_id,
        "year": y,
        "year_quarter": f"{y}-{q}",
        "year_month": f"{y:04d}-{m:02d}",
        "business_date": book_date,
        "branch": branch,
        "staff_id": to_text(row.get("人员工号")),
        "manager_id": to_text(row.get("主管工号")),
        "policy_no": policy_no,
        "outlet_name": outlet,
        "broker_company": broker,
        "project_name": project,
        "city": city,
        "broker_staff_id": to_text(row.get("证券方销售人员工号")),
        "self_insured_flag": to_text(row.get("自保件标记")),
        "apply_date": parse_excel_date(row.get("投保时间")),
        "underwrite_date": parse_excel_date(row.get("承保时间")),
        "book_date": parse_excel_date(row.get("入账时间")),
        "product_code": product_code,
        "product_name": product_name,
        "long_short": to_text(row.get("长短险")),
        "pay_years": pay_years,
        "guarantee_years": to_text(row.get("保障年限")),
        "pay_mode": pay_mode,
        "annuity_flag": to_text(row.get("是否商保年金产品")),
        "social_security_flag": to_text(row.get("是否社会保障型产品")),
        "product_design": to_text(row.get("产品设计分类")),
        "pension_flag": to_text(row.get("是否个人养老金")),
        "product_type_raw": to_text(row.get("产品类型")),
        "product_kind": kind,
        "product_category": category,
        "product_value_type": value_type,
        "pay_bucket": parse_pay_bucket(pay_years, pay_mode),
        "qijiao_fen": to_fen(row.get("期交保费")),
        "zhesuan_fen": to_fen(row.get("折算保费")),
        "nianhua_guibao_fen": to_fen(row.get("年化规保")),
        "jiazhi_guibao_fen": to_fen(row.get("价值规保")),
        "policies": to_int(row.get("承保件数")),
        "qijiao_assess_fen": to_fen(row.get("期交保费（机构考核口径）")),
        "total_premium_fen": to_fen(row.get("总保费")),
    }
    fingerprint = "|".join(str(d[k]) for k in (
        "policy_no", "business_date", "branch", "staff_id", "product_code",
        "product_name", "pay_years", "qijiao_fen", "zhesuan_fen",
        "nianhua_guibao_fen", "policies", "total_premium_fen",
    ))
    d["row_hash"] = hashlib.md5(fingerprint.encode("utf-8")).hexdigest()
    return d


def transform_hr(row: Dict, import_id: int) -> Optional[Dict]:
    if is_subtotal(row):
        return None
    stat_month = to_text(row.get("统计日期"))
    staff_id = to_text(row.get("人员代码"))
    if not stat_month or not staff_id:
        return None
    m = re.match(r"(\d{4})-(\d{1,2})", stat_month)
    if not m:
        return None
    y, mo = int(m.group(1)), int(m.group(2))
    start_hc = float(row.get("月初在职人力") or 0)
    end_hc = float(row.get("月末在职人力") or 0)
    return {
        "import_id": import_id,
        "stat_month": f"{y:04d}-{mo:02d}",
        "stat_year": y,
        "stat_month_num": mo,
        "hire_year": to_int(row.get("入职年"), 0) or None,
        "hire_month": to_int(row.get("入职月"), 0) or None,
        "branch": to_text(row.get("销售机构名称")),
        "sales_sequence": to_text(row.get("销售序列")),
        "dept_code": to_text(row.get("营业部CODE")),
        "group_code": to_text(row.get("营业组CODE")),
        "rank_name": to_text(row.get("职等")),
        "level_name": to_text(row.get("职级")),
        "staff_id": staff_id,
        "staff_name": to_text(row.get("人员姓名")),
        "tenure_bucket": to_text(row.get("月末司龄区间")),
        "business_mode": to_text(row.get("业务模式名称")),
        "month_start_hc": start_hc,
        "month_end_hc": end_hc,
        "month_avg_hc": (start_hc + end_hc) / 2.0,
    }


BUSINESS_COLS = [
    "import_id", "year", "year_quarter", "year_month", "business_date", "row_hash",
    "branch", "staff_id", "manager_id", "policy_no", "outlet_name", "broker_company",
    "project_name", "city", "broker_staff_id", "self_insured_flag", "apply_date",
    "underwrite_date", "book_date", "product_code", "product_name", "long_short",
    "pay_years", "guarantee_years", "pay_mode", "annuity_flag", "social_security_flag",
    "product_design", "pension_flag", "product_type_raw", "product_kind",
    "product_category", "product_value_type", "pay_bucket", "qijiao_fen",
    "zhesuan_fen", "nianhua_guibao_fen", "jiazhi_guibao_fen", "policies",
    "qijiao_assess_fen", "total_premium_fen",
]
HR_COLS = [
    "import_id", "stat_month", "stat_year", "stat_month_num", "hire_year",
    "hire_month", "branch", "sales_sequence", "dept_code", "group_code",
    "rank_name", "level_name", "staff_id", "staff_name", "tenure_bucket",
    "business_mode", "month_start_hc", "month_end_hc", "month_avg_hc",
]


def import_business(path: str, file_name: str, mode: str = "incremental") -> Dict:
    from .product_catalog import load_product_catalog
    catalog = load_product_catalog()
    rows = _read_sheet_rows(path, header_row=5, start_row=6,
                            expected=BUSINESS_HEADERS, label="业务报表")
    with db_session() as conn:
        cur = conn.execute(
            "INSERT INTO import_log(file_name,file_type,mode,rows_read,rows_written,imported_at,note) "
            "VALUES (?,?,?,?,?,?,?)", (file_name, "business", mode, len(rows), 0,
                                      datetime.now().isoformat(timespec="seconds"), "")
        )
        import_id = cur.lastrowid
        if mode == "replace":
            conn.execute("DELETE FROM raw_business")
        data = [d for r in rows if (d := _transform_business(r, import_id, catalog))]
        placeholders = ",".join("?" for _ in BUSINESS_COLS)
        sql = f"INSERT OR IGNORE INTO raw_business ({','.join(BUSINESS_COLS)}) VALUES ({placeholders})"
        before = conn.total_changes
        conn.executemany(sql, [tuple(d[c] for c in BUSINESS_COLS) for d in data])
        written = conn.total_changes - before
        conn.execute("UPDATE import_log SET rows_written=? WHERE id=?", (written, import_id))
        conn.commit()
    return {"rows_read": len(rows), "rows_written": written, "import_id": import_id}


def import_hr(path: str, file_name: str, mode: str = "incremental") -> Dict:
    rows = _read_sheet_rows(path, header_row=10, start_row=11,
                            expected=HR_HEADERS, label="人力报表")
    with db_session() as conn:
        cur = conn.execute(
            "INSERT INTO import_log(file_name,file_type,mode,rows_read,rows_written,imported_at,note) "
            "VALUES (?,?,?,?,?,?,?)", (file_name, "hr", mode, len(rows), 0,
                                      datetime.now().isoformat(timespec="seconds"),
                                      "已剔除小计行")
        )
        import_id = cur.lastrowid
        data = [d for r in rows if (d := transform_hr(r, import_id))]
        if mode == "replace":
            conn.execute("DELETE FROM raw_hr")
        placeholders = ",".join("?" for _ in HR_COLS)
        sql = (f"INSERT OR REPLACE INTO raw_hr ({','.join(HR_COLS)}) VALUES ({placeholders})")
        before = conn.total_changes
        conn.executemany(sql, [tuple(d[c] for c in HR_COLS) for d in data])
        written = conn.total_changes - before
        conn.execute("UPDATE import_log SET rows_written=? WHERE id=?", (written, import_id))
        conn.commit()
    return {"rows_read": len(rows), "rows_written": written, "import_id": import_id}


def _cell_code(value) -> str:
    """代码 / 缴费方式：数值型单元格规范为整数文本，避免 '4297.0'。"""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return to_text(value)


EXPENSE_COLS = [
    "import_id", "product_name", "product_code", "pay_mode", "total_rate", "fixed_rate",
    "var_fee_rate", "var_salary_rate", "var_service_rate", "issue_start", "issue_end",
    "issue_fee_rate", "issue_salary_rate", "issue_service_rate",
    "surplus_fee_rate", "surplus_salary_rate", "surplus_service_rate",
    "cur_hq_surplus_salary_fen", "cur_hq_surplus_service_fen",
    "year_hq_surplus_salary_fen", "year_hq_surplus_service_fen",
]


def _wan_to_fen(value):
    """原台账总公司结余费用单位为万元，统一折算为「分」存整数。"""
    v = to_float(value)
    return None if v is None else int(round(v * WAN_TO_FEN))


def import_expense(path: str, file_name: str) -> Dict:
    """费用台账：严格按固定两层表头校验，按「产品 × 缴费方式」整表覆盖。"""
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
    finally:
        wb.close()
    if len(rows) < 3:
        raise ValueError("费用台账为空或表头缺失")
    validate_expense_headers(rows[0], rows[1])

    def g(r, i):
        return r[i] if i < len(r) else None

    data = []
    for r in rows[2:]:
        name = to_text(g(r, 0))
        if not name:
            continue
        code = _cell_code(g(r, 1))
        pay_mode = _cell_code(g(r, 2))
        if not code and not pay_mode and name.startswith(
                ("当前年月总公司结余费用中", "当年即按自然月", "填报说明")):
            break  # 数据区结束，进入底部口径说明
        if not code or not pay_mode:
            raise ValueError(f"费用台账第 {len(data) + 3} 行缺少产品代码或缴费方式：{name}")
        data.append({
            "import_id": 0,
            "product_name": name,
            "product_code": code,
            "pay_mode": pay_mode,
            "total_rate": to_float(g(r, 3)),
            "fixed_rate": to_float(g(r, 4)),
            "var_fee_rate": to_float(g(r, 5)),
            "var_salary_rate": to_float(g(r, 6)),
            "var_service_rate": to_float(g(r, 7)),
            "issue_start": _cell_code(g(r, 8)),
            "issue_end": _cell_code(g(r, 9)),
            "issue_fee_rate": to_float(g(r, 10)),
            "issue_salary_rate": to_float(g(r, 11)),
            "issue_service_rate": to_float(g(r, 12)),
            "surplus_fee_rate": to_float(g(r, 13)),
            "surplus_salary_rate": to_float(g(r, 14)),
            "surplus_service_rate": to_float(g(r, 15)),
            "cur_hq_surplus_salary_fen": _wan_to_fen(g(r, 16)),
            "cur_hq_surplus_service_fen": _wan_to_fen(g(r, 17)),
            "year_hq_surplus_salary_fen": _wan_to_fen(g(r, 18)),
            "year_hq_surplus_service_fen": _wan_to_fen(g(r, 19)),
        })
    with db_session() as conn:
        cur = conn.execute(
            "INSERT INTO import_log(file_name,file_type,mode,rows_read,rows_written,imported_at,note) "
            "VALUES (?,?,?,?,?,?,?)", (file_name, "expense", "replace", len(data), 0,
                                      datetime.now().isoformat(timespec="seconds"),
                                      "按产品×缴费方式整表覆盖")
        )
        import_id = cur.lastrowid
        conn.execute("DELETE FROM expense_data")
        for d in data:
            d["import_id"] = import_id
        placeholders = ",".join("?" for _ in EXPENSE_COLS)
        sql = f"INSERT OR REPLACE INTO expense_data ({','.join(EXPENSE_COLS)}) VALUES ({placeholders})"
        conn.executemany(sql, [tuple(d[c] for c in EXPENSE_COLS) for d in data])
        conn.execute("UPDATE import_log SET rows_written=? WHERE id=?", (len(data), import_id))
        conn.commit()
    return {"rows_read": len(data), "rows_written": len(data), "import_id": import_id}
