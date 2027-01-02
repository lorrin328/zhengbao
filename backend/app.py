"""证保经营分析工作台 —— FastAPI 入口。"""
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import STATIC_DIR
from .db.connection import db_session
from .api.routes import router

app = FastAPI(title="证保经营分析工作台", version="1.0.0")
app.include_router(router)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.on_event("startup")
def startup():
    """初始化表结构与督导目标；首次启动且库为空时自动导入 excel 目录最新文件。"""
    with db_session() as conn:
        count = conn.execute("SELECT COUNT(*) FROM raw_business").fetchone()[0]
    if count == 0:
        from .config import EXCEL_DIR
        from .etl.excel_pipeline import import_business, import_expense, import_hr
        if EXCEL_DIR.exists():
            for kw, fn in (("业务报表", import_business), ("人力报表", import_hr),
                           ("费用", import_expense)):
                cands = [p for p in EXCEL_DIR.glob("*.xlsx") if kw in p.name]
                if cands:
                    p = max(cands, key=lambda x: x.stat().st_mtime)
                    fn(str(p), p.name, "replace")
    from .config import EXCEL_DIR
    with db_session() as conn:
        pre_cnt = conn.execute("SELECT COUNT(*) FROM raw_prerecord").fetchone()[0]
    if pre_cnt == 0 and EXCEL_DIR.exists():
        cands = [p for p in EXCEL_DIR.glob("预录终版*.xlsx")]
        if cands:
            from .etl.prerecord_pipeline import import_prerecord
            import_prerecord(str(max(cands, key=lambda x: x.stat().st_mtime)))


@app.get("/")
def index():
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/health")
def health():
    return {"status": "ok"}
