"""数据库连接管理。"""
import sqlite3
from contextlib import contextmanager
from ..config import DATA_DIR, DB_PATH
from .schema import init_db


def get_conn() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    init_db(conn)
    return conn


@contextmanager
def db_session():
    conn = get_conn()
    try:
        yield conn
    finally:
        conn.close()
