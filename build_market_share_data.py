"""从 IMA 知识库「证保业务报表」的「同业」sheet 缓存提取市场份额数据并入库。

数据源：MCP 工具返回的 tool-results 缓存（fetch_media_content 全文 + search_knowledge_chunk_pro 分片）。
生成：backend/data/market_share_seed.json，并写入 backend/data/workbench.db 的
      market_share / market_share_rank / market_share_status 三张表。
"""
import glob
import json
import os
import re
import sqlite3
from collections import defaultdict

ROOT = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(os.path.expanduser("~"), ".workbuddy", "projects")
OUT_JSON = os.path.join(ROOT, "backend", "data", "market_share_seed.json")
DB = os.path.join(ROOT, "backend", "data", "workbench.db")

INSURERS = ["太平", "信诚", "中宏", "中意", "泰康", "同方", "友邦"]


def norm_date(s):
    m = re.match(r"^(\d{4})/(\d{1,2})/(\d{1,2})", str(s).strip())
    return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else ""


def num(s):
    s = str(s or "").strip()
    if not s or s.startswith("#") or s in ("-", "—"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def cells(line):
    """按 | 拆分并去掉行首连续空列，保留列间空单元格。

    IMA 导出的 Markdown 表格行首常见 '|'、'||'、'|||' 三种前缀，
    去掉前导空列后，标题/表头/数据行的列索引才能对齐。
    """
    parts = [x.strip() for x in line.strip().split("|")]
    while parts and not parts[0]:
        parts.pop(0)
    while parts and not parts[-1]:
        parts.pop()
    return parts


def parse_sheet(sec, source, out):
    """解析单个「同业」sheet 段落。"""
    m = re.search(r"统计日期\|(\d{4}/\d{1,2}/\d{1,2})", sec)
    stat_date = norm_date(m.group(1)) if m else ""
    lines = sec.split("\n")

    # 1) 各保司保费排名表
    rank_start = None
    for i, line in enumerate(lines):
        if "各保司保费排名" in line:
            rank_start = i
            break
    if rank_start is not None:
        seen_rank = False
        for line in lines[rank_start:]:
            cs = cells(line)
            if not cs or cs[0] in ("总计", "合计"):
                break
            if len(cs) < 8:
                continue
            name = cs[0]
            if name not in INSURERS:
                if seen_rank:
                    break
                continue
            qijiao, q_rank, q_share = num(cs[1]), num(cs[2]), num(cs[3])
            total, t_rank, t_share = num(cs[4]), num(cs[5]), num(cs[6])
            channel = cs[7]
            if q_rank is None or q_rank > 30 or t_rank is None or t_rank > 30:
                # 防止把后续趋势表的占比数值误当排名行
                if seen_rank:
                    break
                continue
            seen_rank = True
            if stat_date and (q_share is not None or t_share is not None):
                out["rank"][(stat_date, name)] = {
                    "stat_date": stat_date, "insurer": name,
                    "qijiao_wan": qijiao, "qijiao_rank": q_rank,
                    "qijiao_share": q_share, "total_wan": total,
                    "total_rank": t_rank, "total_share": t_share,
                    "channel": channel, "source": source,
                }

    # 2) 市场地位「证保合计」行（整体我司期交/总保费及行业总量）
    for line in lines:
        cs = cells(line)
        if len(cs) >= 12 and cs[0] == "合计" and cs[1] == "证保合计":
            qijiao, ind_q, q_rank, q_share = num(cs[3]), num(cs[4]), cs[5], num(cs[6])
            total, ind_t, t_rank, t_share = num(cs[8]), num(cs[9]), cs[10], num(cs[11])
            if stat_date and q_share is not None and t_share is not None:
                out["status"][stat_date] = {
                    "stat_date": stat_date, "qijiao_wan": qijiao,
                    "industry_qijiao_wan": ind_q, "qijiao_rank": q_rank,
                    "qijiao_share": q_share, "total_wan": total,
                    "industry_total_wan": ind_t, "total_rank": t_rank,
                    "total_share": t_share, "source": source,
                }
            break

    # 3) 占比趋势表：首期/总保费 × 中信/广发
    for i, line in enumerate(lines):
        cs = cells(line)
        if not cs:
            continue
        head = cs[0]
        if "首期占比趋势" not in head and "总保费占比趋势" not in head:
            continue
        metric = "期交" if "首期占比趋势" in head else "总保费"
        cm = re.search(r"（([^）]+)）", head)
        channel = cm.group(1).strip() if cm else "中信"
        if i + 1 >= len(lines):
            continue
        dcs = cells(lines[i + 1])
        if not dcs or dcs[0] != "日期":
            continue
        dates = []
        prev = ""
        for raw_dt in dcs[1:]:
            dt = norm_date(raw_dt)
            # 原表 2026 年 1 月两列误写为 2025/01/18、2025/01/25，按时间顺序纠正
            if dt and prev and dt < prev and prev[:4] == "2026" and dt[:4] == "2025":
                dt = "2026" + dt[4:]
            dates.append(dt)
            if dt:
                prev = dt
        for row in lines[i + 2:]:
            rcs = cells(row)
            if not rcs or len(rcs) < 2:
                break
            name = rcs[0]
            if name not in INSURERS:
                break
            for j, dt in enumerate(dates):
                val = num(rcs[j + 1]) if j + 1 < len(rcs) else None
                if not dt or val is None:
                    continue
                key = (dt, channel, metric, name)
                # 后读到的报表若统计日期更晚，则覆盖同键（取最新报表口径）
                if key not in out["trend"] or stat_date >= out["trend"][key]["source_date"]:
                    out["trend"][key] = {
                        "stat_date": dt, "channel": channel, "metric": metric,
                        "insurer": name, "share": val,
                        "source": source, "source_date": stat_date,
                    }


def main():
    out = {"rank": {}, "status": {}, "trend": {}}
    files = sorted(glob.glob(os.path.join(CACHE, "*", "*", "tool-results", "mcp-ima-mcp-*.txt")))
    # 先处理 chunk 分片，再处理全文（全文日期排序后覆盖，保证最新口径）
    for f in files:
        raw = open(f, encoding="utf-8").read()
        try:
            d = json.loads(raw)
        except Exception:
            continue
        chunks = d.get("results", []) if isinstance(d, dict) else []
        if not chunks and isinstance(d, dict) and "content" in d:
            chunks = [{"title": os.path.basename(f), "chunk": d["content"]}]
        for c in chunks:
            sec = c.get("chunk", "")
            if "[同业]" not in sec and "各保司保费排名" not in sec:
                continue
            if "[同业]" in sec:
                sec = sec[sec.index("[同业]"):]
            src = c.get("title", "")
            parse_sheet(sec, src, out)

    # 清理内部字段
    trend = []
    for k in sorted(out["trend"]):
        r = dict(out["trend"][k])
        r.pop("source_date", None)
        trend.append(r)
    rank = [out["rank"][k] for k in sorted(out["rank"])]
    status = [out["status"][k] for k in sorted(out["status"])]
    seed = {"trend": trend, "rank": rank, "status": status}
    os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(seed, f, ensure_ascii=False, separators=(",", ":"))

    conn = sqlite3.connect(DB)
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS market_share (
      stat_date TEXT NOT NULL, channel TEXT NOT NULL, metric TEXT NOT NULL,
      insurer TEXT NOT NULL, share REAL, source TEXT,
      PRIMARY KEY (stat_date, channel, metric, insurer));
    CREATE TABLE IF NOT EXISTS market_share_rank (
      stat_date TEXT NOT NULL, insurer TEXT NOT NULL,
      qijiao_wan REAL, qijiao_rank REAL, qijiao_share REAL,
      total_wan REAL, total_rank REAL, total_share REAL,
      channel TEXT, source TEXT,
      PRIMARY KEY (stat_date, insurer));
    CREATE TABLE IF NOT EXISTS market_share_status (
      stat_date TEXT PRIMARY KEY, qijiao_wan REAL, industry_qijiao_wan REAL,
      qijiao_rank TEXT, qijiao_share REAL, total_wan REAL,
      industry_total_wan REAL, total_rank TEXT, total_share REAL, source TEXT);
    """)
    conn.execute("DELETE FROM market_share")
    conn.execute("DELETE FROM market_share_rank")
    conn.execute("DELETE FROM market_share_status")
    conn.executemany(
        "INSERT INTO market_share VALUES (:stat_date,:channel,:metric,:insurer,:share,:source)", trend)
    conn.executemany(
        "INSERT INTO market_share_rank VALUES (:stat_date,:insurer,:qijiao_wan,:qijiao_rank,"
        ":qijiao_share,:total_wan,:total_rank,:total_share,:channel,:source)", rank)
    conn.executemany(
        "INSERT INTO market_share_status VALUES (:stat_date,:qijiao_wan,:industry_qijiao_wan,"
        ":qijiao_rank,:qijiao_share,:total_wan,:industry_total_wan,:total_rank,:total_share,:source)", status)
    conn.commit()
    conn.close()
    print(f"已生成 {OUT_JSON}")
    print(f"趋势 {len(trend)} 行 | 排名 {len(rank)} 行 | 市场地位 {len(status)} 行")
    dates = sorted({r["stat_date"] for r in trend})
    print("趋势日期范围:", dates[0], "~", dates[-1], "共", len(dates), "个时间点")
    print("市场地位日期:", [r["stat_date"] for r in status])
    print("排名日期:", sorted({r["stat_date"] for r in rank}))


if __name__ == "__main__":
    main()
