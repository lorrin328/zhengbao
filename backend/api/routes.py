"""统一 API 层：标准响应含 meta.metric/unit/dataSource。"""
from datetime import date, datetime
from typing import Dict, Optional

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from ..config import TARGET_STAGES, TARGET_STAGE_BY_TYPE, TENURE_LABELS, WAN_TO_FEN
from ..db.connection import db_session
from ..etl.excel_pipeline import import_business, import_expense, import_hr
from ..etl.template import TEMPLATE_NAME, TEMPLATE_PATH, build_expense_template
from ..metrics import queries

router = APIRouter(prefix="/api")


def _as_of(as_of: Optional[str]) -> str:
    """默认以系统当前真实日期为「当前」口径基准，随年月自动滚动。"""
    if as_of:
        return as_of[:10]
    return date.today().isoformat()


def _filters(**kwargs) -> Dict:
    return {k: v for k, v in kwargs.items() if v is not None and v != ""}


@router.get("/meta")
def meta():
    m = queries.get_meta()
    m["targetStages"] = TARGET_STAGES
    m["tenureLabels"] = TENURE_LABELS
    return m


@router.get("/board")
def board(
    as_of: Optional[str] = None,
    branch: Optional[str] = None,
    project: Optional[str] = None,
    broker: Optional[str] = None,
    product_kind: Optional[str] = None,
    product_category: Optional[str] = None,
    product_value_type: Optional[str] = None,
    year: Optional[str] = None,
    metric: str = "qijiao",
    granularity: str = "month",
):
    d = _as_of(as_of)
    f = _filters(branch=branch, project=project, broker=broker,
                 product_kind=product_kind, product_category=product_category,
                 product_value_type=product_value_type)
    f_trend = {**f, **_filters(year=year)}
    return {
        "meta": {"asOf": d, "dataSource": "SQLite + Excel 导入管道"},
        "keyMetrics": queries.key_metrics(f, d),
        "trend": queries.trend(f_trend, d, granularity),
        "achievement": queries.achievement(f, d, metric),
        "opening": queries.opening(f, d),
        "hr": queries.hr_analysis(f, d),
        "outlet": queries.outlet_analysis(f, d),
        "product": queries.product_analysis(f, d),
        "alerts": queries.supervision_alerts(f, d),
    }


def _query_filters(request: Request, exclude=()) -> Dict:
    return {k: v for k, v in request.query_params.items() if k not in exclude and v}


@router.get("/key-metrics")
def get_key_metrics(request: Request):
    q = dict(request.query_params)
    return queries.key_metrics(_query_filters(request, ("as_of",)), _as_of(q.get("as_of")))


@router.get("/trend")
def get_trend(request: Request):
    q = dict(request.query_params)
    return queries.trend(_query_filters(request, ("as_of", "granularity")),
                         _as_of(q.get("as_of")), q.get("granularity", "month"))


@router.get("/achievement")
def get_achievement(request: Request):
    q = dict(request.query_params)
    return queries.achievement(_query_filters(request, ("as_of", "metric")),
                               _as_of(q.get("as_of")), q.get("metric", "qijiao"))


@router.get("/opening")
def get_opening(request: Request):
    q = dict(request.query_params)
    return queries.opening(_query_filters(request, ("as_of",)), _as_of(q.get("as_of")))


@router.get("/hr")
def get_hr(request: Request):
    q = dict(request.query_params)
    return queries.hr_analysis(_query_filters(request, ("as_of",)), _as_of(q.get("as_of")))


@router.get("/hr-trend")
def get_hr_trend(request: Request):
    q = dict(request.query_params)
    return queries.hr_trend(
        _query_filters(request, ("as_of", "date_from", "date_to")),
        _as_of(q.get("as_of")), q.get("date_from"), q.get("date_to"),
    )


@router.get("/hr-honor")
def get_hr_honor(request: Request):
    q = dict(request.query_params)
    return queries.hr_honor(_query_filters(request, ("as_of", "limit")),
                            _as_of(q.get("as_of")), int(q.get("limit") or 10))


@router.get("/outlet")
def get_outlet(request: Request):
    q = dict(request.query_params)
    return queries.outlet_analysis(_query_filters(request, ("as_of",)), _as_of(q.get("as_of")))


@router.get("/outlet-trend")
def get_outlet_trend(request: Request):
    q = dict(request.query_params)
    return queries.outlet_trend(
        _query_filters(request, ("as_of", "date_from", "date_to")),
        _as_of(q.get("as_of")), q.get("date_from"), q.get("date_to"),
    )


@router.get("/outlet-honor")
def get_outlet_honor(request: Request):
    q = dict(request.query_params)
    return queries.outlet_honor(_query_filters(request, ("as_of", "limit")),
                                _as_of(q.get("as_of")), int(q.get("limit") or 10))


@router.get("/product")
def get_product(request: Request):
    q = dict(request.query_params)
    return queries.product_analysis(_query_filters(request, ("as_of", "date_from", "date_to")),
                                    _as_of(q.get("as_of")), q.get("date_from"), q.get("date_to"))


@router.get("/product-charts")
def get_product_charts(request: Request):
    q = dict(request.query_params)
    raw = q.get("months")
    months = None if raw is None else [m.strip() for m in raw.split(",") if m.strip()]
    return queries.product_charts(_query_filters(request, ("as_of", "months", "date_from", "date_to")),
                                  _as_of(q.get("as_of")), months,
                                  q.get("date_from"), q.get("date_to"))


@router.get("/expense")
def get_expense(request: Request):
    return queries.expense_analysis(request.query_params.get("as_of"))


@router.get("/market-share")
def get_market_share(request: Request):
    q = dict(request.query_params)
    return queries.market_share(q.get("date_from"), q.get("date_to"))


@router.get("/targets")
def get_targets():
    with db_session() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM target_config ORDER BY period_type,period_key,branch").fetchall()]
    return {"meta": {"metric": "目标配置", "unit": "元", "dataSource": "target_config"}, "data": rows}


@router.put("/targets")
def put_targets(payload: Dict):
    rows = payload.get("rows") or [payload]
    now = datetime.now().isoformat(timespec="seconds")
    with db_session() as conn:
        for r in rows:
            pt = r.get("period_type")
            pk = r.get("period_key")
            br = r.get("branch")
            # 四档开局目标由档位固定时间窗口，忽略前端传入的 period_key，避免错配
            if pt in TARGET_STAGE_BY_TYPE:
                pk = TARGET_STAGE_BY_TYPE[pt]["period_key"]
            elif pt not in ("month", "quarter", "year") or not pk or not br:
                raise HTTPException(400, "period_type/period_key/branch 必填")
            wan = r.get("target_wan")
            fen = r.get("target_fen")
            if wan is None and fen is None:
                raise HTTPException(400, "target_wan 或 target_fen 必填")
            val = int(round(float(wan) * WAN_TO_FEN)) if wan is not None else int(fen)
            conn.execute(
                """INSERT OR REPLACE INTO target_config
                   (period_type,period_key,branch,project_name,metric,target_fen,updated_at)
                   VALUES (?,?,?,?,?,?,?)""",
                (pt, pk, br, r.get("project_name") or "合计",
                 r.get("metric") or "qijiao", val, now),
            )
        conn.commit()
    return {"ok": True, "count": len(rows)}


@router.get("/outlet-config")
def get_outlet_config():
    with db_session() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM outlet_config ORDER BY branch, project_name").fetchall()]
    return {"meta": {"metric": "网点数配置", "unit": "个", "dataSource": "outlet_config"},
            "data": rows}


@router.put("/outlet-config")
def put_outlet_config(payload: Dict):
    rows = payload.get("rows") or [payload]
    now = datetime.now().isoformat(timespec="seconds")
    with db_session() as conn:
        for r in rows:
            br = r.get("branch")
            cnt = r.get("outlet_count")
            if not br or cnt is None:
                raise HTTPException(400, "branch/outlet_count 必填")
            try:
                cnt = int(cnt)
            except (TypeError, ValueError):
                raise HTTPException(400, "outlet_count 必须为整数")
            if cnt < 0:
                raise HTTPException(400, "outlet_count 不能为负")
            conn.execute(
                """INSERT OR REPLACE INTO outlet_config
                   (branch,project_name,outlet_count,updated_at) VALUES (?,?,?,?)""",
                (br, r.get("project_name") or "合计", cnt, now),
            )
        conn.commit()
    return {"ok": True, "count": len(rows)}


@router.delete("/outlet-config")
def delete_outlet_config():
    with db_session() as conn:
        conn.execute("DELETE FROM outlet_config")
        conn.commit()
    return {"ok": True}


@router.get("/templates/expense")
def download_expense_template():
    """下载费用台账固定表头导入模版（Excel）。"""
    if not TEMPLATE_PATH.exists():
        build_expense_template()
    return FileResponse(str(TEMPLATE_PATH), filename=TEMPLATE_NAME,
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def _detect_file_type(path: str, name: str) -> str:
    if "业务" in name:
        return "business"
    if "人力" in name:
        return "hr"
    if "费用" in name:
        return "expense"
    # 文件名无关键词时按表头探测费用台账
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        first = next(wb.active.iter_rows(min_row=1, max_row=1, values_only=True), ())
    finally:
        wb.close()
    texts = {str(x).strip() for x in first if x is not None}
    if "产品名称" in texts and "总费用率" in texts:
        return "expense"
    raise HTTPException(400, "无法自动识别文件类型，请显式指定 file_type")


@router.post("/import")
async def upload_import(
    file: UploadFile = File(...),
    file_type: str = Form("auto"),
    mode: str = Form("incremental"),
):
    name = file.filename or "upload.xlsx"
    tmp = f"/tmp/{datetime.now().strftime('%Y%m%d%H%M%S%f')}_{name}"
    content = await file.read()
    with open(tmp, "wb") as f:
        f.write(content)
    try:
        ftype = _detect_file_type(tmp, name) if file_type == "auto" else file_type
        if ftype == "business":
            res = import_business(tmp, name, mode)
        elif ftype == "hr":
            res = import_hr(tmp, name, mode)
        elif ftype == "expense":
            res = import_expense(tmp, name)
        else:
            raise HTTPException(400, f"不支持的 file_type: {ftype}")
        return {"ok": True, "file_type": ftype, **res}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(400, str(e))
    finally:
        import os
        if os.path.exists(tmp):
            os.remove(tmp)


@router.post("/import-local")
def import_local(file_type: str = "business", mode: str = "incremental", path: Optional[str] = None):
    """本地全量重建入口（命令行/脚本调用）。"""
    from ..config import EXCEL_DIR
    import os
    if path is None:
        files = sorted([f for f in os.listdir(EXCEL_DIR)
                        if f.endswith(".xlsx") and ("业务报表" in f or "人力报表" in f or "费用" in f)],
                       key=lambda x: os.path.getmtime(os.path.join(EXCEL_DIR, x)), reverse=True)
        kw = {"business": "业务报表", "hr": "人力报表", "expense": "费用"}[file_type]
        matched = [f for f in files if kw in f]
        if not matched:
            raise HTTPException(404, f"excel 目录未找到 {kw} 文件")
        path = str(EXCEL_DIR / matched[0])
    if not os.path.exists(path):
        raise HTTPException(404, f"文件不存在: {path}")
    name = os.path.basename(path)
    if file_type == "business":
        res = import_business(path, name, mode)
    elif file_type == "hr":
        res = import_hr(path, name, mode)
    else:
        res = import_expense(path, name)
    return {"ok": True, "file_type": file_type, "path": path, **res}
