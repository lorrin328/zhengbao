"""统一指标查询与聚合。所有公式调用 metrics.formulas，前端不重复实现。"""
import calendar
from collections import defaultdict
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

from ..config import (
    BRANCHES, OPENING_STAGES, OPENING_SUMMARY_WINDOWS, PROJECT_BRANCH, PROJECTS,
    SUMMARY_GROUPS, SUPERVISION_RULES, TENURE_LABELS,
)
from ..db.connection import db_session
from .formulas import fen_to_yuan, pp_diff, rate, safe_divide, yoy


# ============ 时间工具 ============

def _parse_d(s: str) -> date:
    return date.fromisoformat(s[:10])


def _shift_year(d: date) -> date:
    try:
        return d.replace(year=d.year - 1)
    except ValueError:  # 2/29 -> 2/28
        return d.replace(year=d.year - 1, day=28)


def _quarter_start(d: date) -> date:
    return date(d.year, ((d.month - 1) // 3) * 3 + 1, 1)


def _shift_quarter_start(d: date) -> date:
    qs = _quarter_start(d)
    return _shift_year(qs)


def _month_start(d: date) -> date:
    return date(d.year, d.month, 1)


def _week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _windows(as_of: date) -> Dict[str, Tuple[str, str]]:
    """当期与去年同期三组窗口（年月 / 年季 / 当年）。"""
    def mk(s, e):
        return (s.isoformat(), e.isoformat())
    cur_m = mk(_month_start(as_of), as_of)
    prev_m = mk(_month_start(_shift_year(as_of)), _shift_year(as_of))
    cur_q = mk(_quarter_start(as_of), as_of)
    prev_q = mk(_shift_quarter_start(as_of), _shift_year(as_of))
    cur_y = mk(date(as_of.year, 1, 1), as_of)
    prev_y = mk(date(as_of.year - 1, 1, 1), _shift_year(as_of))
    return {
        "month": cur_m, "month_prev": prev_m,
        "quarter": cur_q, "quarter_prev": prev_q,
        "year": cur_y, "year_prev": prev_y,
    }


def _in_window(d: str, win: Tuple[str, str]) -> bool:
    return win[0] <= d <= win[1]


CN_QUARTER = {1: "一", 2: "二", 3: "三", 4: "四"}


def _period_labels(as_of: date) -> Dict[str, str]:
    """「当前年月 / 当前年季 / 当年」按系统当前真实日期自动滚动。"""
    q = (as_of.month - 1) // 3 + 1
    return {
        "month": f"当前年月（{as_of.year}年{as_of.month}月）",
        "quarter": f"当前年季（{as_of.year}年{CN_QUARTER[q]}季度）",
        "year": f"当年（{as_of.year}年）",
        "month_key": f"{as_of.year:04d}-{as_of.month:02d}",
        "quarter_key": f"{as_of.year}-{q}",
        "year_key": str(as_of.year),
    }


# ============ 数据读取 ============

def _where(filters: Dict, alias: str = "") -> Tuple[str, List]:
    p = f"{alias}." if alias else ""
    clauses, args = [], []
    mapping = {
        "branch": f"{p}branch", "project": f"{p}project_name",
        "broker": f"{p}broker_company", "product_kind": f"{p}product_kind",
        "product_category": f"{p}product_category",
        "product_value_type": f"{p}product_value_type",
        "city": f"{p}city", "staff_id": f"{p}staff_id",
    }
    for key, col in mapping.items():
        vals = filters.get(key)
        if vals:
            if isinstance(vals, str):
                vals = [v for v in vals.split(",") if v]
            if vals:
                clauses.append(f"{col} IN ({','.join('?' for _ in vals)})")
                args.extend(vals)
    if filters.get("year"):
        vals = filters["year"] if isinstance(filters["year"], list) else str(filters["year"]).split(",")
        vals = [v for v in vals if v]
        if vals:
            if alias == "h":
                clauses.append(f"{p}stat_year IN ({','.join('?' for _ in vals)})")
            else:
                clauses.append(f"{p}year IN ({','.join('?' for _ in vals)})")
            args.extend(vals)
    if filters.get("date_from"):
        clauses.append(f"{p}{'stat_month' if alias == 'h' else 'business_date'} >= ?")
        args.append(filters["date_from"])
    if filters.get("date_to"):
        clauses.append(f"{p}{'stat_month' if alias == 'h' else 'business_date'} <= ?")
        args.append(filters["date_to"])
    return (" WHERE " + " AND ".join(clauses)) if clauses else "", args


def fetch_business(filters: Optional[Dict] = None) -> List[Dict]:
    f = filters or {}
    where, args = _where(f)
    with db_session() as conn:
        rows = conn.execute(f"SELECT * FROM raw_business{where}", args).fetchall()
    return [dict(r) for r in rows]


def fetch_hr(filters: Optional[Dict] = None) -> List[Dict]:
    f = {k: v for k, v in (filters or {}).items()
         if k not in ("product_kind", "product_category", "product_value_type", "broker", "city")}
    where, args = _where(f, alias="h")
    with db_session() as conn:
        rows = conn.execute(f"SELECT * FROM raw_hr h{where}", args).fetchall()
    return [dict(r) for r in rows]


def get_meta() -> Dict:
    with db_session() as conn:
        min_d = conn.execute("SELECT MIN(business_date) FROM raw_business").fetchone()[0]
        max_d = conn.execute("SELECT MAX(business_date) FROM raw_business").fetchone()[0]
        years = [r[0] for r in conn.execute(
            "SELECT DISTINCT year FROM raw_business ORDER BY year").fetchall()]
        months = [r[0] for r in conn.execute(
            "SELECT DISTINCT year_month FROM raw_business "
            "WHERE year_month IS NOT NULL AND year_month <> '' ORDER BY year_month").fetchall()]
        branches = [r[0] for r in conn.execute(
            "SELECT DISTINCT branch FROM raw_business WHERE branch IS NOT NULL ORDER BY branch").fetchall()]
        projects = [r[0] for r in conn.execute(
            "SELECT DISTINCT project_name FROM raw_business WHERE project_name IS NOT NULL ORDER BY project_name").fetchall()]
        brokers = [r[0] for r in conn.execute(
            "SELECT DISTINCT broker_company FROM raw_business WHERE broker_company IS NOT NULL ORDER BY broker_company").fetchall()]
        kinds = [r[0] for r in conn.execute(
            "SELECT DISTINCT product_kind FROM raw_business ORDER BY product_kind").fetchall()]
        cats = [r[0] for r in conn.execute(
            "SELECT DISTINCT product_category FROM raw_business ORDER BY product_category").fetchall()]
        vtypes = [r[0] for r in conn.execute(
            "SELECT DISTINCT product_value_type FROM raw_business ORDER BY product_value_type").fetchall()]
        biz_count = conn.execute("SELECT COUNT(*) FROM raw_business").fetchone()[0]
        hr_count = conn.execute("SELECT COUNT(*) FROM raw_hr").fetchone()[0]
        exp_count = conn.execute("SELECT COUNT(*) FROM expense_data").fetchone()[0]
        imports = [dict(r) for r in conn.execute(
            "SELECT * FROM import_log ORDER BY id DESC LIMIT 20").fetchall()]
        outlet_config = [dict(r) for r in conn.execute(
            "SELECT * FROM outlet_config ORDER BY branch, project_name").fetchall()]
    today = date.today()
    return {
        "asOf": max_d, "minDate": min_d, "today": today.isoformat(),
        "periodLabels": _period_labels(today),
        "years": years, "months": months, "branches": branches, "projects": projects,
        "brokers": brokers, "productKinds": kinds, "productCategories": cats,
        "productValueTypes": vtypes,
        "counts": {"business": biz_count, "hr": hr_count, "expense": exp_count},
        "imports": imports, "outletConfig": outlet_config,
    }


def _wrap(metric: str, unit: str, data, as_of: str, source: str = "raw_business + raw_hr") -> Dict:
    return {
        "meta": {"metric": metric, "unit": unit, "dataSource": source, "asOf": as_of},
        "data": data,
    }


# ============ 一、当年证保关键指标 ============

# 价值型产品年度目标（万元）：规模目标 1100 万、期交目标 6205 万
VALUE_SCALE_TARGET_WAN = 1100.0
VALUE_QIJIAO_TARGET_WAN = 6205.0


def key_metrics(filters: Dict, as_of: str) -> Dict:
    """对齐展现表头关键指标，按保费达成情况 / 人力情况 / 网点经营情况三组展示。

    公式说明：
    - 保费达成情况：当年价值型产品规模保费（年化规保）/ 期交保费实际达成，
      分别除以规模目标 1100 万元、期交目标 6205 万元得达成率；
    - 当年人员开单率 / 人均产能 / 网点活动率 / 网均产能均为月均口径（逐月求和再相除）；
    - 「当年百万专员数」「当年百万网点数」均按当年期交保费≥100万元的去重工号/网点统计。
    """
    d = _parse_d(as_of)
    wins = _windows(d)
    h = hr_analysis(filters, as_of)["data"]
    o = outlet_analysis(filters, as_of)["data"]

    def total_row(rows):
        return next((r for r in rows if r.get("summary") == "证保合计"), None)

    hr_tot = total_row(h["rows"])
    out_tot = total_row(o["rows"])
    hr_m = (hr_tot or {}).get("periods", {}).get("month", {})
    hr_y = (hr_tot or {}).get("periods", {}).get("year", {})
    out_y = (out_tot or {}).get("periods", {}).get("year", {})

    # 当年价值型产品实际达成 + 当年百万专员：按工号汇总当年期交保费，≥100万元（1亿分）
    by_staff = defaultdict(int)
    value_scale_fen, value_qijiao_fen = 0, 0
    for r in fetch_business(filters):
        if not _in_window(r["business_date"], wins["year"]):
            continue
        if r["staff_id"]:
            by_staff[r["staff_id"]] += r["qijiao_fen"]
        if r["product_value_type"] == "价值型":
            value_scale_fen += r["nianhua_guibao_fen"]
            value_qijiao_fen += r["qijiao_fen"]
    million_staff = sum(1 for v in by_staff.values() if v >= 100 * 1_000_000)

    scale_target = VALUE_SCALE_TARGET_WAN * 10_000
    qijiao_target = VALUE_QIJIAO_TARGET_WAN * 10_000
    value_scale = fen_to_yuan(value_scale_fen)
    value_qijiao = fen_to_yuan(value_qijiao_fen)

    groups = [
        {"title": "保费达成情况", "items": [
            {"name": "价值型产品规模目标", "sub": "价值型产品规模", "spec": "用万元",
             "kind": "money", "value": scale_target},
            {"name": "价值型产品规模实际达成", "sub": "价值型产品规模", "spec": "用万元",
             "kind": "money", "value": value_scale},
            {"name": "价值型产品规模达成率", "sub": "价值型产品规模", "spec": "用百分比",
             "kind": "rate1", "value": value_scale / scale_target if scale_target else None},
            {"name": "价值型产品期交目标", "sub": "价值型产品期交", "spec": "用万元",
             "kind": "money", "value": qijiao_target},
            {"name": "价值型产品期交实际达成", "sub": "价值型产品期交", "spec": "用万元",
             "kind": "money", "value": value_qijiao},
            {"name": "价值型产品期交达成率", "sub": "价值型产品期交", "spec": "用百分比",
             "kind": "rate1", "value": value_qijiao / qijiao_target if qijiao_target else None},
        ]},
        {"title": "人力情况", "items": [
            {"name": "当前在职人力", "spec": "用人数", "kind": "int", "value": hr_m.get("headcount")},
            {"name": "当年人员开单率", "spec": "用百分比", "kind": "rate1", "value": hr_y.get("activeRate")},
            {"name": "当年人均产能", "spec": "用万元，小数点后2位", "kind": "money", "value": hr_y.get("perCapita")},
            {"name": "当年百万专员数", "spec": "用个数", "kind": "int", "value": million_staff},
        ]},
        {"title": "网点经营情况", "items": [
            {"name": "当年网点活动率", "spec": "用百分比，百分比后2位", "kind": "rate2", "value": out_y.get("activeRate")},
            {"name": "当年网均产能", "spec": "用万元，小数点后2位", "kind": "money", "value": out_y.get("avgOutletProd")},
            {"name": "当年百万网点数", "spec": "用个数", "kind": "int", "value": out_y.get("millionOutlets")},
        ]},
    ]
    items = [it for g in groups for it in g["items"]]
    return _wrap("当年证保关键指标", "万元 / 人 / % / 个",
                 {"items": items, "groups": groups}, as_of)


# ============ 二、业务趋势 ============

def trend(filters: Dict, as_of: str, granularity: str = "month") -> Dict:
    rows = fetch_business(filters)
    d = _parse_d(as_of)
    week_win = (_week_start(d).isoformat(), min(_week_start(d) + timedelta(days=6), d).isoformat())
    wins = {
        "day": (as_of, as_of), "week": week_win,
        "quarter": (_quarter_start(d).isoformat(), as_of),
        "year": (date(d.year, 1, 1).isoformat(), as_of),
    }
    labels = {"day": "当日", "week": "当周", "quarter": "当季", "year": "当年"}
    kpi = {}
    for name, win in wins.items():
        sel = [r for r in rows if _in_window(r["business_date"], win)]
        kpi[f"{labels[name]}期交"] = fen_to_yuan(sum(r["qijiao_fen"] for r in sel))
        kpi[f"{labels[name]}规保"] = fen_to_yuan(sum(r["nianhua_guibao_fen"] for r in sel))

    # 图表序列：按日/周/月/年
    def bucket(ds: str) -> str:
        dt = _parse_d(ds)
        if granularity == "day":
            return ds
        if granularity == "week":
            return _week_start(dt).isoformat()
        if granularity == "quarter":
            return f"{dt.year}-{(dt.month - 1)//3 + 1}"
        if granularity == "year":
            return str(dt.year)
        return ds[:7]

    agg = defaultdict(lambda: [0, 0])
    for r in rows:
        k = bucket(r["business_date"])
        agg[k][0] += r["qijiao_fen"]
        agg[k][1] += r["nianhua_guibao_fen"]
    series = [{"period": k, "qijiao": fen_to_yuan(v[0]), "guibao": fen_to_yuan(v[1])}
              for k, v in sorted(agg.items())]
    return _wrap("业务趋势（期交/年化规保）", "元", {"kpi": kpi, "series": series,
                                         "granularity": granularity}, as_of)


# ============ 通用行维度（机构 × 项目） ============

def _row_groups(rows: List[Dict]) -> List[Tuple[str, str, List[Dict]]]:
    groups = defaultdict(list)
    for r in rows:
        groups[(r.get("branch") or "其他", r.get("project_name") or "其他")].append(r)
    items = [(b, p, rs) for (b, p), rs in sorted(groups.items()) if p != "其他"]
    # 补齐展现表头 8 个固定项目：无出单项目保留空行（金额显示「—」，网点数取配置值）
    have = {(b, p) for b, p, _ in items}
    present = {b for b, _ in groups if b != "其他"}
    for p in PROJECTS:
        b = PROJECT_BRANCH.get(p)
        if b in present and (b, p) not in have:
            items.append((b, p, []))
    items.sort(key=lambda x: (x[0], x[1]))
    return items


def _append_summary_display(groups: List[Tuple[str, str, List[Dict]]]):
    """返回 (机构小计 + 项目明细) 标准 display，并追加四行汇总分组。

    每项为 (branch, project, rows, summary_label, pairs)：
    - 常规行 summary_label=None, pairs=None
    - 汇总行 branch=汇总标签, project='', summary_label=标签, pairs=纳入的(机构,项目)清单
    """
    display = []
    by_branch = defaultdict(list)
    for b, p, rs in groups:
        by_branch[b].append((p, rs))
    for b in sorted(by_branch):
        merged = [r for _, rs in by_branch[b] for r in rs]
        display.append((b, "小计", merged, None, None))
        for p, rs in by_branch[b]:
            display.append((b, p, rs, None, None))
    proj = [(b, p, rs) for b, p, rs in groups if p != "小计"]
    for label, kw in SUMMARY_GROUPS:
        sel = [(b, p, rs) for b, p, rs in proj if kw is None or kw in p]
        if kw is not None and not sel:
            continue
        merged = [r for _, _, rs in sel for r in rs]
        display.append((label, "", merged, label, [(b, p) for b, p, _ in sel]))
    return display


def _resolve_group_target(tgt_map: Dict[Tuple[str, str], int],
                          pairs: List[Tuple[str, str]]) -> Optional[int]:
    """汇总分组目标：逐机构优先取「合计」，否则取该机构在分组内各项目目标之和。"""
    by_b = defaultdict(list)
    for b, p in pairs:
        by_b[b].append(p)
    total, has = 0, False
    for b, ps in by_b.items():
        if (b, "合计") in tgt_map:
            total += tgt_map[(b, "合计")]
            has = True
        else:
            for p in ps:
                v = tgt_map.get((b, p))
                if v is not None:
                    total += v
                    has = True
    return total if has else None


def _period_sums(rows: List[Dict], win: Tuple[str, str]) -> Dict[str, int]:
    sel = [r for r in rows if _in_window(r["business_date"], win)]
    return {
        "qijiao": sum(r["qijiao_fen"] for r in sel),
        "guibao": sum(r["nianhua_guibao_fen"] for r in sel),
        "policies": sum(max(0, r["policies"]) for r in sel),
    }


def _active_staff(rows: List[Dict], win: Tuple[str, str]) -> set:
    return {r["staff_id"] for r in rows
            if _in_window(r["business_date"], win) and r["staff_id"]
            and r["policies"] > 0 and r["zhesuan_fen"] > 0}


def _active_outlets(rows: List[Dict], win: Tuple[str, str]) -> set:
    return {r["outlet_name"] for r in rows
            if _in_window(r["business_date"], win) and r["outlet_name"]
            and r["policies"] > 0}


# ============ 月均口径（当年四项指标） ============

def _month_windows(win: Tuple[str, str]) -> List[Tuple[str, str]]:
    """把期间按自然月拆成月度窗口，首尾按 win 截断。"""
    start, end = _parse_d(win[0]), _parse_d(win[1])
    out = []
    cur = date(start.year, start.month, 1)
    while cur <= end:
        nxt = date(cur.year + (cur.month == 12), (cur.month % 12) + 1, 1)
        m_end = nxt - timedelta(days=1)
        out.append((max(cur, start).isoformat(), min(m_end, end).isoformat()))
        cur = nxt
    return out


def _monthly_staff(rows: List[Dict], wins: List[Tuple[str, str]]) -> int:
    """各月开单人力之和（每月按当月去重工号计）。"""
    return sum(len(_active_staff(rows, w)) for w in wins)


def _monthly_outlets(rows: List[Dict], wins: List[Tuple[str, str]]) -> int:
    """各月活动网点之和（每月按当月去重网点计）。"""
    return sum(len(_active_outlets(rows, w)) for w in wins)


def _monthly_qijiao(rows: List[Dict], wins: List[Tuple[str, str]]) -> int:
    """各月期交保费之和（分）。"""
    return sum(sum(r["qijiao_fen"] for r in rows if _in_window(r["business_date"], w))
               for w in wins)


def _monthly_hc(hr_rows: List[Dict], wins: List[Tuple[str, str]],
                pairs: Optional[List[Tuple[str, str]]],
                scope: Tuple[str, str]) -> Optional[float]:
    """各月平均在职人力之和；每月平均在职人力 = (当月月初人力 + 当月月末人力) / 2。"""
    vals = [(_group_headcount(hr_rows, w, pairs, "avg") if pairs is not None
             else _hr_headcount(hr_rows, w, scope, "avg")) for w in wins]
    vals = [v for v in vals if v is not None]
    return sum(vals) if vals else None


# ============ 三、业务达成情况 ============

def _get_targets(period_type: str, period_key: str, metric: str) -> Dict[Tuple[str, str], int]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT branch, project_name, target_fen FROM target_config "
            "WHERE period_type=? AND period_key=? AND metric=?",
            (period_type, period_key, metric),
        ).fetchall()
    return {(r["branch"], r["project_name"]): r["target_fen"] for r in rows}


def _resolve_target(tgt_map: Dict[Tuple[str, str], int], b: str, p: str) -> Optional[int]:
    """项目行精确取项目目标；机构小计优先取「合计」，否则汇总该机构下所有项目目标。"""
    if p != "小计":
        return tgt_map.get((b, p))
    if (b, "合计") in tgt_map:
        return tgt_map[(b, "合计")]
    vals = [v for (bb, pp), v in tgt_map.items() if bb == b and pp != "合计"]
    return sum(vals) if vals else None


def achievement(filters: Dict, as_of: str, metric: str = "qijiao") -> Dict:
    d = _parse_d(as_of)
    wins = _windows(d)
    labels = _period_labels(d)
    rows = fetch_business(filters)
    col = "qijiao_fen" if metric == "qijiao" else "nianhua_guibao_fen"
    periods = [
        ("month", labels["month"], labels["month_key"], "month", "month_prev"),
        ("quarter", labels["quarter"], labels["quarter_key"], "quarter", "quarter_prev"),
        ("year", labels["year"], labels["year_key"], "year", "year_prev"),
    ]
    targets = {}
    for ptype, _, pkey, _, _ in periods:
        targets[ptype] = _get_targets(ptype, pkey, metric)

    display = _append_summary_display(_row_groups(rows))

    out = []
    for b, p, rs, summary, pairs in display:
        item = {"branch": b, "project": p, "periods": {}}
        if summary:
            item["summary"] = summary
        for ptype, label, pkey, wkey, pkey_win in periods:
            cur_sel = [r for r in rs if _in_window(r["business_date"], wins[wkey])]
            cur = sum(r[col] for r in cur_sel)
            prev = sum(r[col] for r in rs if _in_window(r["business_date"], wins[pkey_win]))
            has_data = bool(cur_sel)
            tgt_fen = (_resolve_group_target(targets[ptype], pairs) if summary
                       else _resolve_target(targets[ptype], b, p))
            item["periods"][ptype] = {
                "target": fen_to_yuan(tgt_fen),
                "achieved": fen_to_yuan(cur) if has_data else None,
                "rate": rate(cur, tgt_fen) if (has_data and tgt_fen is not None) else None,
                "yoy": yoy(cur, prev) if has_data else None,
            }
        out.append(item)
    return _wrap(f"业务达成情况（{'期交保费' if metric == 'qijiao' else '年化规保'}）", "元",
                 {"rows": out, "metric": metric, "periodLabels": labels,
                  "targetConfigured": sum(len(v) for v in targets.values())}, as_of)


# ============ 四、27年首季业务达成情况 ============

def _prerecord_conversion(filters: Dict, biz_rows: List[Dict]) -> Dict:
    """预录转化：以「预录终版」投保单为基数，按投保单号匹配业务报表实际承保。

    预录保费取「期交保费」列，与 raw_business.qijiao_fen 完全同口径；
    承保窗口取 2027 首季（2027-01-01 ~ 2027-03-31）。
    """
    with db_session() as conn:
        pre = [dict(r) for r in conn.execute(
            "SELECT * FROM raw_prerecord ORDER BY branch, project_name, apply_no").fetchall()]
    info = {
        "source": "预录终版 (1).xlsx / 终版", "applyDate": "",
        "rows": [], "totals": [], "conclusion": [],
        "summary": {"preCount": 0, "premium": 0, "underCount": 0, "underPremium": 0,
                    "unconvertedCount": 0, "unconvertedPremium": 0,
                    "countRate": None, "premiumRate": None},
    }
    if not pre:
        return info

    def _hit(v, key):
        vals = filters.get(key)
        if not vals:
            return True
        if isinstance(vals, str):
            vals = [x for x in vals.split(",") if x]
        return str(v) in [str(x) for x in vals]

    pre = [r for r in pre if _hit(r["branch"], "branch")
           and _hit(r["project_name"], "project") and _hit(r["broker_company"], "broker")]
    if not pre:
        return info

    biz_by_no = {r["policy_no"]: r for r in biz_rows
                 if r.get("policy_no") and "2027-01-01" <= r["business_date"] <= "2027-03-31"}
    apply_dates = sorted({r["apply_date"] for r in pre if r["apply_date"]})
    info["source"] = pre[0].get("source_file") or "预录终版 / 终版"
    info["applyDate"] = apply_dates[0] if apply_dates else ""

    agg = {}
    unconverted = []
    for r in pre:
        key = (r["branch"], r["project_name"])
        a = agg.setdefault(key, {"branch": r["branch"], "project": r["project_name"],
                                 "broker": r["broker_company"], "preCount": 0, "preFen": 0,
                                 "underCount": 0, "underFen": 0})
        a["preCount"] += 1
        a["preFen"] += r["qijiao_fen"] or 0
        b = biz_by_no.get(r["apply_no"])
        if b:
            a["underCount"] += 1
            a["underFen"] += b["qijiao_fen"] or 0
        else:
            unconverted.append(r)

    def _mk(label, pre_n, pre_fen, und_n, und_fen, branch="", project="", broker=""):
        return {
            "label": label, "branch": branch, "project": project, "broker": broker,
            "preCount": pre_n, "premium": fen_to_yuan(pre_fen),
            "underCount": und_n, "underPremium": fen_to_yuan(und_fen),
            "countRate": und_n / pre_n if pre_n else None,
            "premiumRate": und_fen / pre_fen if pre_fen else None,
        }

    order = [(PROJECT_BRANCH.get(p), p) for p in PROJECTS]
    keys = [k for k in order if k in agg] + [k for k in sorted(agg) if k not in order]
    rows = []
    for k in keys:
        a = agg[k]
        rows.append(_mk("", a["preCount"], a["preFen"], a["underCount"], a["underFen"],
                        branch=a["branch"], project=a["project"], broker=a["broker"]))

    def _sum(items, label):
        return _mk(label, sum(x["preCount"] for x in items),
                   sum(int(round(x["premium"] * 100)) for x in items),
                   sum(x["underCount"] for x in items),
                   sum(int(round(x["underPremium"] * 100)) for x in items))

    total = _sum(rows, "证券合计")
    gf = _sum([x for x in rows if x["broker"] == "广发证券"], "广发证券小计")
    zx = _sum([x for x in rows if x["broker"] == "中信证券"], "中信证券小计")
    info["rows"] = rows
    info["totals"] = [total, gf, zx]
    info["summary"] = {
        "preCount": total["preCount"], "premium": total["premium"],
        "underCount": total["underCount"], "underPremium": total["underPremium"],
        "unconvertedCount": total["preCount"] - total["underCount"],
        "unconvertedPremium": round(total["premium"] - total["underPremium"], 2),
        "countRate": total["countRate"], "premiumRate": total["premiumRate"],
    }

    # 结论：基于当期实际数据动态生成（结论中金额统一用万元）
    s = info["summary"]
    wan = lambda yuan: yuan / 10000.0
    concl = [
        f"总体转化：预录 {s['preCount']} 件 / {wan(s['premium']):,.2f} 万元（期交保费口径），"
        f"实际承保 {s['underCount']} 件 / {wan(s['underPremium']):,.2f} 万元，"
        f"件数转化率 {s['countRate']*100:.1f}%、保费转化率 {s['premiumRate']*100:.1f}%；"
        f"未转化 {s['unconvertedCount']} 件 / {wan(s['unconvertedPremium']):,.2f} 万元。",
    ]
    un_fen = [(r["qijiao_fen"] or 0, r) for r in unconverted]
    un_fen.sort(key=lambda x: -x[0])
    top_sum = sum(x[0] for x in un_fen[:2])
    if s["unconvertedPremium"] > 0 and un_fen:
        orgs = "/".join(sorted({r["project_name"] or r["sale_org"] for _, r in un_fen[:2]}))
        concl.append(
            f"未转化集中度：前 2 件大额预录（{orgs}）合计 {wan(fen_to_yuan(top_sum)):,.2f} 万元，"
            f"占未转化期交保费的 {top_sum / (s['unconvertedPremium']*100) * 100:.1f}%；"
            f"其中含批扣失败 {sum(1 for _, r in un_fen if r['status'] == '批扣失败')} 件，"
            f"其余多为承保中在途件，建议优先跟进大额件批扣与核保进度。"
        )
    ranked = sorted([x for x in rows if x["premiumRate"] is not None],
                    key=lambda x: -x["premiumRate"])
    if len(ranked) >= 2:
        best, worst = ranked[0], ranked[-1]
        concl.append(
            f"项目分化：{best['project']} 保费转化率最高（{best['premiumRate']*100:.1f}%，"
            f"件数 {best['countRate']*100:.1f}%）；{worst['project']} 最低"
            f"（{worst['premiumRate']*100:.1f}%，件数 {worst['countRate']*100:.1f}%），"
            f"两者相差 {(best['premiumRate']-worst['premiumRate'])*100:.1f} 个百分点。"
        )
    concl.append(
        f"渠道对比：广发证券件数转化率 {gf['countRate']*100:.1f}%、保费转化率 {gf['premiumRate']*100:.1f}%；"
        f"中信证券件数转化率 {zx['countRate']*100:.1f}%、保费转化率 {zx['premiumRate']*100:.1f}%。"
    )
    info["conclusion"] = concl
    return info


def opening(filters: Dict, as_of: str) -> Dict:
    """27 年首季三窗口达成 + 督导分阶段追踪 + 预录转化。目标来自 2027 督导安排附件一。"""
    rows = fetch_business(filters)
    f_branches = filters.get("branch")
    if isinstance(f_branches, str):
        f_branches = [x for x in f_branches.split(",") if x]
    branches = [b for b in BRANCHES if not f_branches or b in f_branches]

    with db_session() as conn:
        t_rows = conn.execute("SELECT * FROM opening_target").fetchall()
    targets = {(r["stage"], r["phase"], r["branch"]): r["target_fen"] for r in t_rows}

    def sum_biz(start: str, end: str, br: Optional[str] = None) -> int:
        return sum(r["qijiao_fen"] for r in rows
                   if start <= r["business_date"] <= end
                   and (br is None or r["branch"] == br))

    def prev_window(start: str, end: str) -> Tuple[str, str]:
        return (_shift_year(_parse_d(start)).isoformat(),
                _shift_year(_parse_d(end)).isoformat())

    summary = []
    for label, (start, end) in OPENING_SUMMARY_WINDOWS.items():
        p_start, p_end = prev_window(start, end)
        for br in branches + ["总计"]:
            cur = sum_biz(start, end, None if br == "总计" else br)
            prev = sum_biz(p_start, p_end, None if br == "总计" else br)
            tgt = sum(v for (st, ph, b), v in targets.items()
                      if ((label == "2027年首爆周" and st == "首战阶段" and "首爆周" in ph)
                          or (label == "2027年首战阶段" and st == "首战阶段")
                          or (label == "2027年决战阶段" and st == "决战阶段"))
                      and (br == "总计" or b == br))
            has_data = any(start <= r["business_date"] <= end for r in rows)
            summary.append({
                "window": label, "branch": br,
                "target": fen_to_yuan(tgt),
                "achieved": fen_to_yuan(cur) if has_data else None,
                "rate": rate(cur, tgt) if has_data else None,
                "yoy": yoy(cur, prev) if has_data else None,
                "hasData": has_data,
            })

    # 督导分阶段明细
    stages = []
    for stage, phases in OPENING_STAGES.items():
        phase_rows = []
        cum_tgt, cum_ach = 0, 0
        for phase, start, end in phases:
            p_start, p_end = prev_window(start, end)
            tgt = sum(v for (st, ph, b), v in targets.items() if st == stage and ph == phase)
            ach = sum_biz(start, end)
            prev = sum_biz(p_start, p_end)
            has_data = any(start <= r["business_date"] <= end for r in rows)
            cum_tgt += tgt
            cum_ach += ach
            phase_rows.append({
                "phase": phase, "start": start, "end": end,
                "target": fen_to_yuan(tgt),
                "achieved": fen_to_yuan(ach) if has_data else None,
                "rate": rate(ach, tgt) if has_data else None,
                "yoy": yoy(ach, prev) if has_data else None,
                "cumTarget": fen_to_yuan(cum_tgt),
                "cumAchieved": fen_to_yuan(cum_ach) if has_data else None,
                "cumRate": rate(cum_ach, cum_tgt) if has_data else None,
                "hasData": has_data,
            })
        stage_data = any(p["hasData"] for p in phase_rows)
        stages.append({"stage": stage, "phases": phase_rows,
                       "target": fen_to_yuan(cum_tgt),
                       "achieved": fen_to_yuan(cum_ach) if stage_data else None,
                       "rate": rate(cum_ach, cum_tgt) if stage_data else None})

    return _wrap("27年首季业务达成情况（期交保费）", "元",
                 {"summary": summary, "stages": stages,
                  "rules": SUPERVISION_RULES,
                  "prerecord": _prerecord_conversion(filters, rows)},
                 as_of, "raw_business + 2027督导安排v1.1 + 预录终版")


# ============ 五、人员分析 ============

def _hr_headcount(hr_rows: List[Dict], win: Tuple[str, str], scope: Tuple[str, str],
                  mode: str = "avg") -> Optional[float]:
    """人力口径：
    - mode='current'（当前年月）：期末月月末在职人力之和，即「目前在职人力」。
    - mode='avg'（当前年季 / 当年）：统计时段内各月 (月初在职人力 + 月末在职人力)/2 的平均值。

    人力报表仅到分公司维度，项目行沿用所属机构口径（前端注明）。
    """
    br = scope[0]
    sel = [r for r in hr_rows
           if win[0][:7] <= r["stat_month"] <= win[1][:7] and r["branch"] == br]
    months = sorted({r["stat_month"] for r in sel})
    if not months:
        return None
    if mode == "current":
        last = months[-1]
        return sum(r["month_end_hc"] for r in sel if r["stat_month"] == last)
    return sum((r["month_start_hc"] + r["month_end_hc"]) / 2.0 for r in sel) / len(months)


def _group_headcount(hr_rows: List[Dict], win: Tuple[str, str],
                     pairs: List[Tuple[str, str]], mode: str = "avg") -> Optional[float]:
    """汇总分组人力：按机构去重求和，避免同一机构多项目重复累加。"""
    branches = sorted({b for b, _ in pairs})
    vals = [_hr_headcount(hr_rows, win, (b, None), mode) for b in branches]
    vals = [v for v in vals if v is not None]
    return sum(vals) if vals else None


def hr_analysis(filters: Dict, as_of: str) -> Dict:
    d = _parse_d(as_of)
    wins = _windows(d)
    biz = fetch_business(filters)
    # 人力报表按分公司维度（无项目列）
    f_hr = {k: v for k, v in filters.items()
            if k in ("branch", "year") and k != "year"}
    hr = fetch_hr(f_hr)
    display = _append_summary_display(_row_groups(biz))

    periods = [("month", "month", "month_prev"),
               ("quarter", "quarter", "quarter_prev"),
               ("year", "year", "year_prev")]
    out = []
    for b, p, rs, summary, pairs in display:
        item = {"branch": b, "project": p, "periods": {}, "note": ""}
        if summary:
            item["summary"] = summary
        for ptype, wkey, prevkey in periods:
            cur_win, prev_win = wins[wkey], wins[prevkey]
            if ptype in ("quarter", "year"):
                # 当季/当年统一月均口径：Σ每月开单人力 / Σ每月平均在职人力
                # 每月平均在职人力 = (当月月初人力 + 当月月末人力) / 2
                cw, pw = _month_windows(cur_win), _month_windows(prev_win)
                gp = pairs if summary else None
                hc_s = _monthly_hc(hr, cw, gp, (b, p))
                hc_p = _monthly_hc(hr, pw, gp, (b, p))
                st_s, st_p = _monthly_staff(rs, cw), _monthly_staff(rs, pw)
                q_s, q_p = _monthly_qijiao(rs, cw), _monthly_qijiao(rs, pw)
                n = len(cw)
                cur_rate, prev_rate = rate(st_s, hc_s), rate(st_p, hc_p)
                pc, pc_prev = safe_divide(q_s, hc_s), safe_divide(q_p, hc_p)
                item["periods"][ptype] = {
                    "headcount": None if hc_s is None else round(hc_s / n, 2),
                    "activeStaff": round(st_s / n, 2),
                    "activeRate": cur_rate,
                    "activeRateYoY": pp_diff(cur_rate, prev_rate),
                    "perCapita": fen_to_yuan(pc) if pc is not None else None,
                    "perCapitaYoY": yoy(pc, pc_prev) if pc is not None and pc_prev is not None else None,
                    "activePerCapita": fen_to_yuan(safe_divide(q_s, st_s)),
                }
                continue
            mode = "current" if ptype == "month" else "avg"
            # 人力数列：当前年月=月末在职人力，当前年季/当年=期间各月(月初+月末)/2均值
            hc = (_group_headcount(hr, cur_win, pairs, mode) if summary
                  else _hr_headcount(hr, cur_win, (b, p), mode))
            hc_prev = (_group_headcount(hr, prev_win, pairs, mode) if summary
                       else _hr_headcount(hr, prev_win, (b, p), mode))
            # 开单率/人均产能分母统一用当月平均在职人力 = (月初+月末)/2
            hc_avg = (_group_headcount(hr, cur_win, pairs, "avg") if summary
                      else _hr_headcount(hr, cur_win, (b, p), "avg"))
            hc_avg_prev = (_group_headcount(hr, prev_win, pairs, "avg") if summary
                           else _hr_headcount(hr, prev_win, (b, p), "avg"))
            staff = len(_active_staff(rs, cur_win))
            staff_prev = len(_active_staff(rs, prev_win))
            q = sum(r["qijiao_fen"] for r in rs if _in_window(r["business_date"], cur_win))
            q_prev = sum(r["qijiao_fen"] for r in rs if _in_window(r["business_date"], prev_win))
            cur_rate = rate(staff, hc_avg)
            prev_rate = rate(staff_prev, hc_avg_prev)
            pc, pc_prev = safe_divide(q, hc_avg), safe_divide(q_prev, hc_avg_prev)
            item["periods"][ptype] = {
                "headcount": None if hc is None else round(hc, 2),
                "activeStaff": staff,
                "activeRate": cur_rate,
                "activeRateYoY": pp_diff(cur_rate, prev_rate),
                "perCapita": fen_to_yuan(pc) if pc is not None else None,
                "perCapitaYoY": yoy(pc, pc_prev) if pc is not None and pc_prev is not None else None,
                "activePerCapita": fen_to_yuan(safe_divide(q, staff)),
            }
        if p not in ("小计", ""):
            item["note"] = "人力报表仅到分公司维度，项目行人力数沿用所属机构口径"
        elif summary:
            item["note"] = "按券商圈定项目汇总，人力按机构去重"
        out.append(item)
    return _wrap("人员分析", "人 / 元", {"rows": out, "periodLabels": _period_labels(d)}, as_of,
                 "raw_business + raw_hr（已剔除小计行）")


def _month_hc(hr_rows: List[Dict], win: Tuple[str, str],
              branches: List[str], mode: str = "avg") -> Optional[float]:
    """按机构集合去重汇总指定月份的在职人力。
    mode='avg'：(月初+月末)/2；mode='end'：月末在职人力。
    """
    if not branches:
        return 0
    sel = [r for r in hr_rows
           if r["stat_month"] == win[0][:7] and r["branch"] in branches]
    months = sorted({r["stat_month"] for r in sel})
    if not months:
        return None
    last = months[-1]
    rows = [r for r in sel if r["stat_month"] == last]
    if mode == "end":
        return sum(r["month_end_hc"] for r in rows)
    return sum((r["month_start_hc"] + r["month_end_hc"]) / 2.0 for r in rows)


def _monthly_mean(months: List[Dict], key: str) -> Optional[float]:
    """趋势图均值：所选条件区间内有数据各月的算术平均。"""
    vals = [m[key] for m in months if m.get(key) is not None]
    return round(sum(vals) / len(vals), 6) if vals else None


def hr_trend(filters: Dict, as_of: str,
             date_from: Optional[str] = None,
             date_to: Optional[str] = None) -> Dict:
    """人员开单率与人均产能月度趋势（按起止年月 + 机构/项目/证券公司筛选）。

    开单率=当月开单工号数/月均在职人力；人均产能=当月期交保费/月均在职人力。
    月均在职人力=(月初在职人力+月末在职人力)/2；人力报表仅到分公司维度，
    按筛选结果涉及的机构去重汇总（与「证保合计」行一致）。
    """
    d = _parse_d(as_of)
    win = _month_window(date_from, date_to) or _windows(d)["year"]
    rows = fetch_business(filters)
    f_hr = {k: v for k, v in filters.items() if k == "branch" and v}
    hr = fetch_hr(f_hr)
    branches = sorted({r["branch"] for r in rows
                       if r["branch"] and r["project_name"] and r["project_name"] != "其他"})
    months = []
    for w in _month_windows(win):
        active = _active_staff(rows, w)
        hc = _month_hc(hr, w, branches, "avg")
        hc_end = _month_hc(hr, w, branches, "end")
        q = sum(r["qijiao_fen"] for r in rows if _in_window(r["business_date"], w))
        months.append({
            "month": w[0][:7],
            "activeStaff": len(active),
            "headcount": None if hc is None else round(hc, 2),
            "monthEndHc": None if hc_end is None else round(hc_end, 2),
            "activeRate": rate(len(active), hc),
            "qijiao": fen_to_yuan(q),
            "perCapita": fen_to_yuan(safe_divide(q, hc)) if hc else None,
        })
    return _wrap("人员开单率与人均产能趋势", "% / 元",
                 {"months": months, "branches": branches,
                  "avg": {"activeRate": _monthly_mean(months, "activeRate"),
                          "perCapita": _monthly_mean(months, "perCapita")},
                  "dateFrom": date_from, "dateTo": date_to}, as_of)


def _staff_names() -> Dict[str, str]:
    """从人力报表取每个工号最新的非空姓名。"""
    with db_session() as conn:
        rows = conn.execute(
            "SELECT staff_id, staff_name FROM raw_hr "
            "WHERE staff_id IS NOT NULL AND staff_name IS NOT NULL AND staff_name <> '' "
            "ORDER BY stat_month, id"
        ).fetchall()
    names = {}
    for r in rows:
        names[r["staff_id"]] = r["staff_name"]
    return names


def _staff_tenures() -> Dict[str, str]:
    """从人力报表取每个工号最新的月末司龄区间，转成中文展示文案。"""
    with db_session() as conn:
        rows = conn.execute(
            "SELECT staff_id, tenure_bucket FROM raw_hr "
            "WHERE staff_id IS NOT NULL AND tenure_bucket IS NOT NULL AND tenure_bucket <> '' "
            "ORDER BY stat_month, id"
        ).fetchall()
    tenures = {}
    for r in rows:
        bucket = r["tenure_bucket"]
        tenures[r["staff_id"]] = TENURE_LABELS.get(bucket, bucket)
    return tenures


def _staff_honor_top(rows: List[Dict], names: Dict[str, str], tenures: Dict[str, str],
                     win: Tuple[str, str], limit: int) -> Tuple[List[Dict], int]:
    """在指定窗口内按（机构×项目×出单工号）汇总期交保费，降序取前 N 名。"""
    agg = defaultdict(int)
    for r in rows:
        sid = r["staff_id"]
        if sid and _in_window(r["business_date"], win):
            agg[(r["branch"] or "—", r["project_name"] or "—", sid)] += r["qijiao_fen"]
    top = sorted(agg.items(), key=lambda x: (-x[1], x[0]))[:limit]
    items = [{"rank": i + 1, "branch": b, "project": p,
              "staff_id": sid, "staff_name": names.get(sid, "") or "—",
              "tenure": tenures.get(sid, "—"),
              "qijiao": fen_to_yuan(fen)}
             for i, ((b, p, sid), fen) in enumerate(top)]
    return items, len(agg)


def hr_honor(filters: Dict, as_of: str, limit: int = 10) -> Dict:
    """人员荣誉榜：当月与当年两张前 N 榜单，均按期交保费降序。"""
    d = _parse_d(as_of)
    wins = _windows(d)
    rows = fetch_business(filters)
    names = _staff_names()
    tenures = _staff_tenures()
    lim = max(1, int(limit))
    month_items, month_total = _staff_honor_top(rows, names, tenures, wins["month"], lim)
    year_items, year_total = _staff_honor_top(rows, names, tenures, wins["year"], lim)
    return _wrap("人员荣誉榜", "元",
                 {"month": wins["month"][0][:7], "year": str(d.year), "asOf": as_of,
                  "limit": lim, "monthItems": month_items, "yearItems": year_items,
                  "monthStaff": month_total, "yearStaff": year_total,
                  "items": month_items, "totalStaff": month_total}, as_of)


# ============ 六、网点分析 ============

def _load_outlet_config() -> Dict[Tuple[str, str], int]:
    with db_session() as conn:
        rows = conn.execute("SELECT branch, project_name, outlet_count FROM outlet_config").fetchall()
    return {(r["branch"], r["project_name"]): int(r["outlet_count"]) for r in rows}


def _resolve_outlet_count(cfg: Dict[Tuple[str, str], int], b: str, p: str,
                          rs: List[Dict]) -> int:
    """精确项目配置 -> 机构「合计」-> 该机构项目配置之和 -> 回退去重网点数。"""
    if (b, p) in cfg:
        return cfg[(b, p)]
    if (b, "合计") in cfg:
        return cfg[(b, "合计")]
    vals = [v for (bb, pp), v in cfg.items() if bb == b and pp != "合计"]
    if vals:
        return sum(vals)
    return len({r["outlet_name"] for r in rs if r["outlet_name"]})


def _resolve_group_outlet_count(cfg: Dict[Tuple[str, str], int],
                                pairs: List[Tuple[str, str]],
                                proj_rs: Dict[Tuple[str, str], List[Dict]]) -> int:
    """汇总分组网点数：按机构去重，优先「合计」，否则分组内项目配置之和，未配置回退去重网点。"""
    by_b = defaultdict(list)
    for b, p in pairs:
        by_b[b].append((p, proj_rs.get((b, p), [])))
    total = 0
    for b, lst in by_b.items():
        if (b, "合计") in cfg:
            total += cfg[(b, "合计")]
        else:
            vals = [cfg[(b, p)] for p, _ in lst if (b, p) in cfg]
            if vals:
                total += sum(vals)
            else:
                total += len({r["outlet_name"] for _, rs in lst for r in rs if r["outlet_name"]})
    return total


def outlet_analysis(filters: Dict, as_of: str) -> Dict:
    d = _parse_d(as_of)
    wins = _windows(d)
    rows = fetch_business(filters)
    groups = _row_groups(rows)
    cfg = _load_outlet_config()
    display = _append_summary_display(groups)
    proj_rs = {(b, p): rs for b, p, rs in groups}

    periods = [("month", "month", "month_prev"),
               ("quarter", "quarter", "quarter_prev"),
               ("year", "year", "year_prev")]
    out = []
    for b, p, rs, summary, pairs in display:
        count = (_resolve_group_outlet_count(cfg, pairs, proj_rs) if summary
                 else _resolve_outlet_count(cfg, b, p, rs))
        item = {"branch": b, "project": p, "outletCount": count, "periods": {}}
        if summary:
            item["summary"] = summary
        for ptype, wkey, prevkey in periods:
            cur_win, prev_win = wins[wkey], wins[prevkey]
            cur_sel = [r for r in rs if _in_window(r["business_date"], cur_win)]
            by_outlet = defaultdict(int)
            for r in cur_sel:
                if r["outlet_name"]:
                    by_outlet[r["outlet_name"]] += r["qijiao_fen"]
            million = sum(1 for v in by_outlet.values() if v >= 100 * 1_000_000)  # 100万元 = 1亿分
            if ptype in ("quarter", "year"):
                # 当季/当年统一月均口径：Σ每月活动网点 / Σ每月网点数，Σ每月期交 / Σ每月网点数
                cw, pw = _month_windows(cur_win), _month_windows(prev_win)
                n = len(cw)
                act_s, act_p = _monthly_outlets(rs, cw), _monthly_outlets(rs, pw)
                q_s, q_p = _monthly_qijiao(rs, cw), _monthly_qijiao(rs, pw)
                den, den_p = count * n, count * n
                cur_rate, prev_rate = rate(act_s, den), rate(act_p, den_p)
                ap, ap_prev = safe_divide(q_s, den), safe_divide(q_p, den_p)
                item["periods"][ptype] = {
                    "activeOutlets": round(act_s / n, 2),
                    "activeRate": cur_rate,
                    "activeRateYoY": pp_diff(cur_rate, prev_rate),
                    "activeOutletProd": fen_to_yuan(safe_divide(q_s, act_s)),
                    "avgOutletProd": fen_to_yuan(ap),
                    "avgOutletProdYoY": yoy(ap, ap_prev) if ap is not None and ap_prev is not None else None,
                    "millionOutlets": million,
                }
                continue
            prev_sel = [r for r in rs if _in_window(r["business_date"], prev_win)]
            active = _active_outlets(rs, cur_win)
            active_prev = _active_outlets(rs, prev_win)
            q = sum(r["qijiao_fen"] for r in cur_sel)
            q_prev = sum(r["qijiao_fen"] for r in prev_sel)
            cur_rate = rate(len(active), count)
            prev_rate = rate(len(active_prev), count)
            item["periods"][ptype] = {
                "activeOutlets": len(active),
                "activeRate": cur_rate,
                "activeRateYoY": pp_diff(cur_rate, prev_rate),
                "activeOutletProd": fen_to_yuan(safe_divide(q, len(active))),
                "avgOutletProd": fen_to_yuan(safe_divide(q, count)),
                "avgOutletProdYoY": yoy(safe_divide(q, count),
                                        safe_divide(q_prev, count)),
                "millionOutlets": million,
            }
        out.append(item)
    return _wrap("网点分析", "个 / 元",
                 {"rows": out, "periodLabels": _period_labels(d),
                  "outletConfigured": len(cfg)}, as_of)


def outlet_trend(filters: Dict, as_of: str,
                 date_from: Optional[str] = None,
                 date_to: Optional[str] = None) -> Dict:
    """网点活动率与网均产能月度趋势（按起止年月 + 机构/项目/证券公司筛选）。

    活动率=当月活动网点/网点数；网均产能=当月期交保费/网点数。
    网点数沿用「网点数配置」页口径：单项目取项目口径，多项目按机构合计优先汇总。
    """
    d = _parse_d(as_of)
    win = _month_window(date_from, date_to) or _windows(d)["year"]
    rows = fetch_business(filters)
    cfg = _load_outlet_config()
    pairs = sorted({(r["branch"], r["project_name"]) for r in rows
                    if r["branch"] and r["project_name"] and r["project_name"] != "其他"})
    proj_rs = {(b, p): [r for r in rows if r["branch"] == b and r["project_name"] == p]
               for b, p in pairs}
    count = (_resolve_outlet_count(cfg, pairs[0][0], pairs[0][1], proj_rs[pairs[0]])
             if len(pairs) == 1 else _resolve_group_outlet_count(cfg, pairs, proj_rs))
    months = []
    for w in _month_windows(win):
        active = _active_outlets(rows, w)
        q = sum(r["qijiao_fen"] for r in rows if _in_window(r["business_date"], w))
        months.append({
            "month": w[0][:7],
            "activeOutlets": len(active),
            "activeRate": rate(len(active), count),
            "qijiao": fen_to_yuan(q),
            "avgOutletProd": fen_to_yuan(safe_divide(q, count)),
        })
    return _wrap("网点活动率与网均产能趋势", "% / 元",
                 {"months": months, "outletCount": count,
                  "avg": {"activeRate": _monthly_mean(months, "activeRate"),
                          "avgOutletProd": _monthly_mean(months, "avgOutletProd")},
                  "dateFrom": date_from, "dateTo": date_to}, as_of)


def _honor_top(rows: List[Dict], win: Tuple[str, str], limit: int) -> Tuple[List[Dict], int]:
    """在指定窗口内按营业网点汇总期交保费，降序取前 N 家。"""
    agg = defaultdict(int)
    for r in rows:
        if r["outlet_name"] and _in_window(r["business_date"], win):
            agg[(r["branch"] or "—", r["project_name"] or "—", r["outlet_name"])] += r["qijiao_fen"]
    top = sorted(agg.items(), key=lambda x: (-x[1], x[0]))[:limit]
    items = [{"rank": i + 1, "branch": b, "project": p, "outlet": o,
              "qijiao": fen_to_yuan(fen)}
             for i, ((b, p, o), fen) in enumerate(top)]
    return items, len(agg)


def outlet_honor(filters: Dict, as_of: str, limit: int = 10) -> Dict:
    """网点荣誉榜：当月与当年两张前 N 榜单，均按期交保费降序。"""
    d = _parse_d(as_of)
    wins = _windows(d)
    rows = fetch_business(filters)
    lim = max(1, int(limit))
    month_items, month_total = _honor_top(rows, wins["month"], lim)
    year_items, year_total = _honor_top(rows, wins["year"], lim)
    return _wrap("网点荣誉榜", "元",
                 {"month": wins["month"][0][:7], "year": str(d.year), "asOf": as_of,
                  "limit": lim, "monthItems": month_items, "yearItems": year_items,
                  "monthOutlets": month_total, "yearOutlets": year_total,
                  "items": month_items, "totalOutlets": month_total}, as_of)


# ============ 七、产品分析 ============

def _month_window(date_from: Optional[str], date_to: Optional[str]) -> Optional[Tuple[str, str]]:
    """起止年月（YYYY-MM）转换为自然日闭区间；缺省一端不设界。"""
    if not date_from and not date_to:
        return None
    start = f"{date_from}-01" if date_from else "0000-01-01"
    if date_to:
        y, m = (int(x) for x in str(date_to).split("-")[:2])
        end = f"{y:04d}-{m:02d}-{calendar.monthrange(y, m)[1]:02d}"
    else:
        end = "9999-12-31"
    return (start, end)


def product_analysis(filters: Dict, as_of: str,
                     date_from: Optional[str] = None,
                     date_to: Optional[str] = None) -> Dict:
    d = _parse_d(as_of)
    win = _month_window(date_from, date_to) or _windows(d)["year"]
    rows = fetch_business(filters)
    display = _append_summary_display(_row_groups(rows))

    res_buckets = ["趸交", "3年"]
    val_buckets = ["趸交", "3年", "5年", "6年", "10年", "15年及以上"]
    all_buckets = val_buckets
    out = []
    for b, p, rs, summary, pairs in display:
        cur = [r for r in rs if _in_window(r["business_date"], win)]
        res = defaultdict(int)
        val = defaultdict(int)
        for r in cur:
            bucket = r["pay_bucket"]
            if r["product_value_type"] == "资源型":
                res[bucket] += r["nianhua_guibao_fen"]
            else:
                val[bucket] += r["nianhua_guibao_fen"]
        by_bucket = {k: res[k] + val[k] for k in all_buckets}
        total_fen = sum(by_bucket.values())  # 占比以展示的六个交期为基准，确保合计 100%
        item = {
            "branch": b, "project": p,
            "resource": {k: fen_to_yuan(res[k]) for k in res_buckets},
            "resourceTotal": fen_to_yuan(sum(res.values())),
            "value": {k: fen_to_yuan(val[k]) for k in val_buckets},
            # 产品合计按交期分布，统计结论为百分比（各交期占产品合计的比重）
            "total": {
                "amount": {k: fen_to_yuan(by_bucket[k]) for k in all_buckets},
                "total": fen_to_yuan(total_fen),
                "share": {k: (by_bucket[k] / total_fen if total_fen else None) for k in all_buckets},
            },
        }
        if summary:
            item["summary"] = summary
        out.append(item)
    return _wrap("产品分析（年化规保 / 产品合计占比）", "元 / %",
                 {"rows": out, "resourceBuckets": res_buckets,
                  "valueBuckets": val_buckets, "allBuckets": all_buckets}, as_of)


PAY_BUCKETS = ["趸交", "3年", "5年", "6年", "10年", "15年及以上", "其他"]


def _share_pie(agg: Dict[str, int], order: Optional[List[str]] = None) -> Dict:
    """按正数金额生成占比结构；分母为各正数项之和，负数冲正不进入饼图。"""
    pos = {k: v for k, v in agg.items() if v > 0}
    keys = ([k for k in order if k in pos] if order
            else sorted(pos, key=lambda k: -pos[k]))
    total = sum(pos[k] for k in keys)
    items = [{"name": k, "value": fen_to_yuan(pos[k]),
              "share": (pos[k] / total if total else None)} for k in keys]
    return {"items": items, "total": fen_to_yuan(total)}


def product_charts(filters: Dict, as_of: str, months: Optional[List[str]] = None,
                   date_from: Optional[str] = None, date_to: Optional[str] = None) -> Dict:
    """产品分析图表数据：按所选年月/起止年月汇总年化规保（规模保费）。

    months=None 表示全部年月；[] 表示未选年月（返回空结构）。
    date_from/date_to 优先，按其闭区间确定纳入的年月。
    """
    rows = fetch_business(filters)
    if date_from or date_to:
        lo, hi = date_from or "0000-01", date_to or "9999-12"
        months = sorted({r["year_month"] for r in rows
                         if r.get("year_month") and lo <= r["year_month"] <= hi})
    elif months is None:
        months = sorted({r["year_month"] for r in rows if r.get("year_month")})
    sel = set(months)
    rows = [r for r in rows if r.get("year_month") in sel]

    def bucket_sum(pred) -> Dict[str, int]:
        agg = defaultdict(int)
        for r in rows:
            if pred(r):
                agg[r.get("pay_bucket") or "其他"] += r["nianhua_guibao_fen"]
        return agg

    pay_term = {
        "buckets": PAY_BUCKETS,
        "resource": _share_pie(bucket_sum(lambda r: r["product_value_type"] == "资源型"), PAY_BUCKETS),
        "value": _share_pie(bucket_sum(lambda r: r["product_value_type"] != "资源型"), PAY_BUCKETS),
        "all": _share_pie(bucket_sum(lambda r: True), PAY_BUCKETS),
    }
    by_product = defaultdict(int)
    for r in rows:
        name = (r.get("product_name") or "未命名产品").strip()
        by_product[name] += r["nianhua_guibao_fen"]
    share = _share_pie(by_product)
    return _wrap("产品分析图表（年化规保 / 规模保费占比）", "元 / %",
                 {"months": months, "payTerm": pay_term,
                  "productShare": {**share, "top5": share["items"][:5]}}, as_of)


# ============ 费用概况（独立视图） ============

def expense_analysis(as_of: Optional[str] = None) -> Dict:
    """费用概况：按「产品 × 缴费方式」匹配台账结余费用率，用业务年化规保
    动态计算当月及当年累计总公司结余费用（薪酬激励 + 客服培训）。

    匹配键：优先「缴费年数P保障年限」（趸交按 1 年），回退「缴费年数」；
    金额与台账一致，以「万元→分」存储（nianhua_guibao_fen × rate 量纲正好对齐）。
    """
    from ..validators.checks import EXPENSE_NOTES
    as_of = (as_of or date.today().isoformat())[:10]
    d = _parse_d(as_of)
    year_start = date(d.year, 1, 1).isoformat()
    cur_month = as_of[:7]
    with db_session() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM expense_data ORDER BY product_code, product_name, pay_mode").fetchall()]
        products = [dict(r) for r in conn.execute(
            "SELECT DISTINCT product_name, product_code FROM raw_business "
            "WHERE product_name IS NOT NULL AND product_name <> '' ORDER BY product_name").fetchall()]
        biz = conn.execute(
            "SELECT product_code, product_name, pay_mode, pay_years, guarantee_years, "
            "business_date, nianhua_guibao_fen FROM raw_business "
            "WHERE business_date >= ? AND business_date <= ?", (year_start, as_of)
        ).fetchall()

    indexed = defaultdict(list)
    for i, r in enumerate(rows):
        indexed[str(r["product_code"] or "").strip()].append((i, r))

    by_row_month = defaultdict(int)
    matched_fen = unmatched_fen = 0
    for r in biz:
        pay = 1 if (not r["pay_years"] or r["pay_years"] <= 0
                    or str(r["pay_mode"] or "").strip() == "趸交") else int(r["pay_years"])
        gua = str(r["guarantee_years"] or "").strip()
        keys = ([f"{pay}P{gua}"] if gua.isdigit() else []) + [str(pay)]
        hit = None
        for k in keys:
            for idx, er in indexed[str(r["product_code"] or "").strip()]:
                if str(er["pay_mode"] or "").strip() == k:
                    hit = idx
                    break
            if hit is not None:
                break
        fen = r["nianhua_guibao_fen"] or 0
        if hit is None:
            unmatched_fen += fen
        else:
            matched_fen += fen
            by_row_month[(hit, str(r["business_date"])[:7])] += fen

    out = []
    month_fen = defaultdict(lambda: [0, 0])  # 年月 -> [薪酬激励分, 客服培训分]
    cur_sal = cur_svc = yr_sal = yr_svc = 0
    for i, r in enumerate(rows):
        item = {k: v for k, v in r.items() if not k.endswith("_fen")}
        sal_rate = r.get("surplus_salary_rate") or 0
        svc_rate = r.get("surplus_service_rate") or 0
        c_sal = c_svc = y_sal = y_svc = 0
        for (ri, mo), fen in by_row_month.items():
            if ri != i:
                continue
            a, b = int(round(fen * sal_rate)), int(round(fen * svc_rate))
            month_fen[mo][0] += a
            month_fen[mo][1] += b
            y_sal += a
            y_svc += b
            if mo == cur_month:
                c_sal += a
                c_svc += b
        item["cur_hq_surplus_salary"] = fen_to_yuan(c_sal)
        item["cur_hq_surplus_service"] = fen_to_yuan(c_svc)
        item["year_hq_surplus_salary"] = fen_to_yuan(y_sal)
        item["year_hq_surplus_service"] = fen_to_yuan(y_svc)
        cur_sal += c_sal
        cur_svc += c_svc
        yr_sal += y_sal
        yr_svc += y_svc
        out.append(item)

    # 当年各月费用趋势（1 月至截至月），累计值与当年合计严格一致
    monthly = []
    cum = 0.0
    for m in range(1, int(cur_month[5:7]) + 1):
        ym = f"{d.year:04d}-{m:02d}"
        sal, svc = month_fen.get(ym, (0, 0))
        fee = round(fen_to_yuan(sal + svc), 2)
        cum = round(cum + fee, 2)
        monthly.append({"month": f"{m}月", "period": ym, "fee": fee,
                        "salary": fen_to_yuan(sal), "service": fen_to_yuan(svc),
                        "cumFee": cum})

    pay_modes = sorted({r["pay_mode"] for r in out if r["pay_mode"]},
                       key=lambda x: (len(x), x))
    summary = {
        "month": cur_month, "year": d.year, "asOf": as_of,
        "curHqSalary": fen_to_yuan(cur_sal), "curHqService": fen_to_yuan(cur_svc),
        "curHqTotal": fen_to_yuan(cur_sal + cur_svc),
        "yearHqSalary": fen_to_yuan(yr_sal), "yearHqService": fen_to_yuan(yr_svc),
        "yearHqTotal": fen_to_yuan(yr_sal + yr_svc),
        "matchedGuibao": fen_to_yuan(matched_fen),
        "unmatchedGuibao": fen_to_yuan(unmatched_fen),
        "monthly": monthly,
    }
    notes = list(EXPENSE_NOTES) + [
        "当月/年总公司结余费用已按业务年化规保 × 台账「结余费用率」动态计算；"
        "缴费方式按「缴费年数P保障年限」匹配（趸交按1年），无P后缀时按缴费年数匹配。",
    ]
    return _wrap("费用概况", "比率 / 元",
                 {"rows": out, "payModes": pay_modes, "productCatalog": products,
                  "notes": notes, "summary": summary},
                 as_of, "expense_data + raw_business（按年化规保动态计算）")


def supervision_alerts(filters: Dict, as_of: str) -> Dict:
    """按 2027 督导规则对机构达成状态做提示。"""
    rows = fetch_business(filters)
    with db_session() as conn:
        t_rows = conn.execute("SELECT * FROM opening_target").fetchall()
    targets = {(r["stage"], r["phase"], r["branch"]): r["target_fen"] for r in t_rows}
    alerts = []
    for stage, phases in OPENING_STAGES.items():
        for phase, start, end in phases:
            for br in BRANCHES:
                tgt = targets.get((stage, phase, br), 0)
                sel = [r for r in rows
                       if start <= r["business_date"] <= end and r["branch"] == br]
                if not sel:
                    continue  # 尚未进入或尚无数据，不做预警
                ach = sum(r["qijiao_fen"] for r in sel)
                if tgt and ach < tgt:
                    alerts.append({
                        "stage": stage, "phase": phase, "branch": br,
                        "target": fen_to_yuan(tgt), "achieved": fen_to_yuan(ach),
                        "rate": rate(ach, tgt),
                        "level": "未达成",
                        "rule": "参见督导安排对应述职触发条件",
                    })
    return _wrap("开局督导预警", "元", {"alerts": alerts}, as_of,
                 "raw_business + 2027督导安排v1.1")


# ============ 市场份额（IMA 业务报表「同业」sheet） ============

def market_share(date_from: Optional[str] = None, date_to: Optional[str] = None) -> Dict:
    """按时间顺序输出我司期交/总保费市占与同业占比趋势。

    默认区间为数据最新年份的 1 月 1 日至最新统计日（当年最新值）；
    传入 date_from/date_to 可按起止日期筛选历年各时间段。
    """
    with db_session() as conn:
        trend = [dict(r) for r in conn.execute(
            "SELECT stat_date,channel,metric,insurer,share FROM market_share "
            "ORDER BY stat_date,channel,metric,insurer").fetchall()]
        rank = [dict(r) for r in conn.execute(
            "SELECT stat_date,insurer,qijiao_wan,qijiao_rank,qijiao_share,"
            "total_wan,total_rank,total_share,channel FROM market_share_rank "
            "ORDER BY stat_date,insurer").fetchall()]
        status = [dict(r) for r in conn.execute(
            "SELECT stat_date,qijiao_wan,industry_qijiao_wan,qijiao_rank,qijiao_share,"
            "total_wan,industry_total_wan,total_rank,total_share FROM market_share_status "
            "ORDER BY stat_date").fetchall()]

    all_dates = sorted({r["stat_date"] for r in trend} |
                       {r["stat_date"] for r in rank} |
                       {r["stat_date"] for r in status})
    if not all_dates:
        return _wrap("市场份额", "%", {
            "dateBounds": {"min": "", "max": ""}, "range": {},
            "latest": None, "ourShare": [], "trend": [], "rank": [],
            "dates": [], "channels": [], "insurers": [],
        }, date.today().isoformat(), "IMA知识库/证保业务报表[同业]")

    bounds = {"min": all_dates[0], "max": all_dates[-1]}
    # 默认：当年（以数据最新日期所在年份为准）最新值
    default_from = f"{bounds['max'][:4]}-01-01"
    default_to = bounds["max"]
    is_default = not date_from and not date_to
    d_from = (date_from or default_from)[:10]
    d_to = (date_to or default_to)[:10]
    if d_from > d_to:
        d_from, d_to = d_to, d_from

    def _in(dt: str) -> bool:
        return d_from <= dt <= d_to

    # 我司市占时间序：市场地位「证保合计」行优先，缺失时由各保司排名表太平行补齐
    by_date = {}
    for r in status:
        if _in(r["stat_date"]):
            by_date[r["stat_date"]] = {k: v for k, v in r.items() if k != "source"}
    for r in rank:
        if r["insurer"] != "太平" or not _in(r["stat_date"]):
            continue
        if r["stat_date"] in by_date:
            continue
        q_wan, q_share = r.get("qijiao_wan"), r.get("qijiao_share")
        t_wan, t_share = r.get("total_wan"), r.get("total_share")
        by_date[r["stat_date"]] = {
            "stat_date": r["stat_date"],
            "qijiao_wan": q_wan,
            "industry_qijiao_wan": q_wan / q_share if q_wan and q_share else None,
            "qijiao_rank": f"{int(r['qijiao_rank'])}/{int(r['qijiao_rank'])+4}" if r.get("qijiao_rank") else "",
            "qijiao_share": q_share,
            "total_wan": t_wan,
            "industry_total_wan": t_wan / t_share if t_wan and t_share else None,
            "total_rank": f"{int(r['total_rank'])}/{int(r['total_rank'])+4}" if r.get("total_rank") else "",
            "total_share": t_share,
        }
    our_share = [by_date[d] for d in sorted(by_date)]
    latest = our_share[-1] if our_share else None

    t_rows = [{k: v for k, v in r.items() if k != "source"} for r in trend if _in(r["stat_date"])]
    r_rows = [{k: v for k, v in r.items() if k != "source"} for r in rank if _in(r["stat_date"])]
    dates = sorted({r["stat_date"] for r in t_rows})
    channels = sorted({r["channel"] for r in t_rows})
    insurers = sorted({r["insurer"] for r in t_rows} | {r["insurer"] for r in r_rows})
    return _wrap("市场份额", "%", {
        "dateBounds": bounds,
        "range": {"from": d_from, "to": d_to, "default": is_default},
        "latest": latest,
        "ourShare": our_share,
        "trend": t_rows,
        "rank": r_rows,
        "dates": dates,
        "channels": channels,
        "insurers": insurers,
    }, d_to, "IMA知识库/证保业务报表[同业]")
