"""SQLite 表结构定义。金额一律以「分」存 INTEGER。"""
import sqlite3
from ..config import OPENING_STAGES, OPENING_TARGETS_WAN, WAN_TO_FEN, BRANCHES

SCHEMA_SQL = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS raw_business (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    import_id INTEGER NOT NULL DEFAULT 0,
    year INTEGER,
    year_quarter TEXT,
    year_month TEXT,
    business_date TEXT NOT NULL,
    row_hash TEXT,
    branch TEXT,
    staff_id TEXT,
    manager_id TEXT,
    policy_no TEXT NOT NULL,
    outlet_name TEXT,
    broker_company TEXT,
    project_name TEXT,
    city TEXT,
    broker_staff_id TEXT,
    self_insured_flag TEXT,
    apply_date TEXT,
    underwrite_date TEXT,
    book_date TEXT,
    product_code TEXT,
    product_name TEXT,
    long_short TEXT,
    pay_years INTEGER,
    guarantee_years TEXT,
    pay_mode TEXT,
    annuity_flag TEXT,
    social_security_flag TEXT,
    product_design TEXT,
    pension_flag TEXT,
    product_type_raw TEXT,
    product_kind TEXT,
    product_category TEXT,
    product_value_type TEXT,
    pay_bucket TEXT,
    qijiao_fen INTEGER NOT NULL DEFAULT 0,
    zhesuan_fen INTEGER NOT NULL DEFAULT 0,
    nianhua_guibao_fen INTEGER NOT NULL DEFAULT 0,
    jiazhi_guibao_fen INTEGER NOT NULL DEFAULT 0,
    policies INTEGER NOT NULL DEFAULT 0,
    qijiao_assess_fen INTEGER NOT NULL DEFAULT 0,
    total_premium_fen INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_biz_date ON raw_business(business_date);
CREATE INDEX IF NOT EXISTS idx_biz_policy ON raw_business(policy_no);
CREATE UNIQUE INDEX IF NOT EXISTS idx_biz_hash ON raw_business(row_hash);
CREATE INDEX IF NOT EXISTS idx_biz_branch_proj ON raw_business(branch, project_name);

CREATE TABLE IF NOT EXISTS raw_hr (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    import_id INTEGER NOT NULL DEFAULT 0,
    stat_month TEXT NOT NULL,
    stat_year INTEGER,
    stat_month_num INTEGER,
    hire_year INTEGER,
    hire_month INTEGER,
    branch TEXT,
    sales_sequence TEXT,
    dept_code TEXT,
    group_code TEXT,
    rank_name TEXT,
    level_name TEXT,
    staff_id TEXT NOT NULL,
    staff_name TEXT,
    tenure_bucket TEXT,
    business_mode TEXT,
    month_start_hc REAL NOT NULL DEFAULT 0,
    month_end_hc REAL NOT NULL DEFAULT 0,
    month_avg_hc REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_hr_month ON raw_hr(stat_month);
CREATE INDEX IF NOT EXISTS idx_hr_staff ON raw_hr(staff_id, stat_month);
CREATE UNIQUE INDEX IF NOT EXISTS idx_hr_unique ON raw_hr(stat_month, staff_id, branch, sales_sequence, dept_code, group_code);

CREATE TABLE IF NOT EXISTS target_config (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    period_type TEXT NOT NULL,   -- month / quarter / year / shoubao_week / shouzhan / juedzhan / q1_2027
    period_key TEXT NOT NULL,    -- 2026-12 / 2026-4 / 2026 / 2027-01-01~2027-01-10 等档位窗口
    branch TEXT NOT NULL,
    project_name TEXT NOT NULL DEFAULT '合计',
    metric TEXT NOT NULL DEFAULT 'qijiao',  -- qijiao / guibao
    target_fen INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_target_key
    ON target_config(period_type, period_key, branch, project_name, metric);

CREATE TABLE IF NOT EXISTS outlet_config (
    branch TEXT NOT NULL,
    project_name TEXT NOT NULL DEFAULT '合计',
    outlet_count INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (branch, project_name)
);

CREATE TABLE IF NOT EXISTS opening_target (
    stage TEXT NOT NULL,
    phase TEXT NOT NULL,
    branch TEXT NOT NULL,
    target_fen INTEGER NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    PRIMARY KEY (stage, phase, branch)
);

CREATE TABLE IF NOT EXISTS import_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_name TEXT NOT NULL,
    file_type TEXT NOT NULL,
    mode TEXT NOT NULL,
    rows_read INTEGER NOT NULL,
    rows_written INTEGER NOT NULL,
    imported_at TEXT NOT NULL,
    note TEXT
);
"""


EXPENSE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS expense_data (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    import_id INTEGER NOT NULL DEFAULT 0,
    product_name TEXT NOT NULL,
    product_code TEXT NOT NULL DEFAULT '',
    pay_mode TEXT NOT NULL DEFAULT '',
    total_rate REAL,
    fixed_rate REAL,
    var_fee_rate REAL,
    var_salary_rate REAL,
    var_service_rate REAL,
    issue_start TEXT,
    issue_end TEXT,
    issue_fee_rate REAL,
    issue_salary_rate REAL,
    issue_service_rate REAL,
    surplus_fee_rate REAL,
    surplus_salary_rate REAL,
    surplus_service_rate REAL,
    cur_hq_surplus_salary_fen INTEGER,
    cur_hq_surplus_service_fen INTEGER,
    year_hq_surplus_salary_fen INTEGER,
    year_hq_surplus_service_fen INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_expense_key
    ON expense_data(product_name, product_code, pay_mode);

-- 市场份额（来源：IMA 知识库「证保业务报表」同业 sheet）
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

-- 预录投保单（来源：excel/预录终版 (1).xlsx「终版」sheet）
CREATE TABLE IF NOT EXISTS raw_prerecord (
    apply_no TEXT PRIMARY KEY,
    branch TEXT, broker_company TEXT, project_name TEXT, sale_org TEXT,
    product_name TEXT, pay_mode TEXT, status TEXT, apply_date TEXT,
    qijiao_fen INTEGER, first_premium_fen INTEGER, scale_premium_fen INTEGER,
    source_file TEXT);
"""


def _migrate_expense(conn: sqlite3.Connection) -> None:
    """v1.0 费用表无「缴费方式」且唯一键按产品，升级为产品×缴期粒度并保留已有行。"""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(expense_data)").fetchall()}
    if cols and "pay_mode" in cols and "cur_hq_surplus_salary_fen" in cols:
        conn.executescript(EXPENSE_TABLE_SQL)  # 确保唯一索引存在
        return
    old = [dict(r) for r in conn.execute("SELECT * FROM expense_data").fetchall()] if cols else []
    if cols:
        conn.execute("DROP TABLE expense_data")
    conn.executescript(EXPENSE_TABLE_SQL)
    keep = ["product_name", "product_code", "total_rate", "fixed_rate",
            "var_fee_rate", "var_salary_rate", "var_service_rate", "issue_start",
            "issue_end", "issue_fee_rate", "issue_salary_rate", "issue_service_rate",
            "surplus_fee_rate", "surplus_salary_rate", "surplus_service_rate"]
    for r in old:
        vals = [r.get(k) for k in keep]
        conn.execute(
            f"INSERT OR IGNORE INTO expense_data ({','.join(keep)}) "
            f"VALUES ({','.join('?' for _ in keep)})", vals,
        )
    conn.commit()


def _seed_market_share(conn: sqlite3.Connection) -> None:
    """市场份额表为空时，从随包内置的 market_share_seed.json 初始化。"""
    import json
    from pathlib import Path
    if conn.execute("SELECT COUNT(*) FROM market_share").fetchone()[0] > 0:
        return
    seed_path = Path(__file__).resolve().parent.parent / "data" / "market_share_seed.json"
    if not seed_path.exists():
        return
    seed = json.loads(seed_path.read_text(encoding="utf-8"))
    conn.executemany(
        "INSERT OR REPLACE INTO market_share VALUES (:stat_date,:channel,:metric,:insurer,:share,:source)",
        seed.get("trend", []))
    conn.executemany(
        "INSERT OR REPLACE INTO market_share_rank VALUES (:stat_date,:insurer,:qijiao_wan,:qijiao_rank,"
        ":qijiao_share,:total_wan,:total_rank,:total_share,:channel,:source)",
        seed.get("rank", []))
    conn.executemany(
        "INSERT OR REPLACE INTO market_share_status VALUES (:stat_date,:qijiao_wan,:industry_qijiao_wan,"
        ":qijiao_rank,:qijiao_share,:total_wan,:industry_total_wan,:total_rank,:total_share,:source)",
        seed.get("status", []))


def _seed_prerecord(conn: sqlite3.Connection) -> None:
    """预录表为空时，从随包内置的 prerecord_seed.json 初始化。"""
    import json
    from pathlib import Path
    if conn.execute("SELECT COUNT(*) FROM raw_prerecord").fetchone()[0] > 0:
        return
    seed_path = Path(__file__).resolve().parent.parent / "data" / "prerecord_seed.json"
    if not seed_path.exists():
        return
    seed = json.loads(seed_path.read_text(encoding="utf-8"))
    if not seed:
        return
    cols = ["apply_no", "branch", "broker_company", "project_name", "sale_org",
            "product_name", "pay_mode", "status", "apply_date",
            "qijiao_fen", "first_premium_fen", "scale_premium_fen", "source_file"]
    conn.executemany(
        "INSERT OR REPLACE INTO raw_prerecord (" + ",".join(cols) + ") VALUES (" +
        ",".join(":" + c for c in cols) + ")",
        [{k: r.get(k) for k in cols} for r in seed],
    )


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_SQL)
    _migrate_expense(conn)
    _seed_market_share(conn)
    _seed_prerecord(conn)
    # 预置 2027 开局督导目标（督导文件附件一，万元 -> 分）
    for stage, phases in OPENING_STAGES.items():
        for phase, start, end in phases:
            key = phase.split("（")[0]
            targets = OPENING_TARGETS_WAN[stage].get(phase) or OPENING_TARGETS_WAN[stage].get(key, {})
            for branch in BRANCHES:
                wan = targets.get(branch)
                if wan is None:
                    continue
                conn.execute(
                    """INSERT OR REPLACE INTO opening_target
                       (stage, phase, branch, target_fen, start_date, end_date)
                       VALUES (?,?,?,?,?,?)""",
                    (stage, phase, branch, int(round(wan * WAN_TO_FEN)), start, end),
                )
    conn.commit()
