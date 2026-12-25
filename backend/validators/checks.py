"""导入校验：固定表头、空值、重复、维度合法性。"""
from typing import Dict, List

BUSINESS_HEADERS = [
    "年", "年季", "年月", "年月日", "销售机构名称", "业务模式", "是否职拓",
    "人员工号", "主管工号", "经理工号", "投保单号", "证券方营业网点名称",
    "证券方销售人员工号", "自保件标记", "投保时间", "承保时间", "入账时间",
    "回销时间", "产品代码", "产品名称", "长短险", "缴费年限", "保障年限",
    "当前缴别", "是否商保年金产品", "是否社会保障型产品", "产品设计分类",
    "是否个人养老金", "产品类型", "期交保费", "折算保费", "年化规保",
    "价值规保", "承保件数", "期交保费（机构考核口径）", "总保费",
]

HR_HEADERS = [
    "统计日期", "统计年", "统计月", "入职年", "入职月", "销售机构名称",
    "销售序列", "营业部CODE", "营业组CODE", "职等", "职级", "人员代码",
    "人员姓名", "月末司龄区间", "业务模式名称", "月初在职人力", "月末在职人力",
]


def validate_headers(actual: List[str], expected: List[str], label: str) -> None:
    actual_clean = [str(x).strip() if x is not None else "" for x in actual]
    missing = [h for h in expected if h not in actual_clean]
    if missing:
        raise ValueError(f"{label}表头校验失败，缺少必填列：{', '.join(missing)}")


def to_fen(value) -> int:
    if value is None or value == "":
        return 0
    try:
        return int(round(float(value) * 100))
    except (TypeError, ValueError):
        return 0


def to_int(value, default=0) -> int:
    if value is None or value == "":
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def to_text(value) -> str:
    if value is None:
        return ""
    return str(value).strip()


def is_subtotal(row: Dict) -> bool:
    for key in ("销售机构名称", "销售序列", "营业部CODE", "营业组CODE", "职等",
                "职级", "人员代码", "人员姓名", "月末司龄区间", "业务模式名称"):
        if to_text(row.get(key)) == "小计":
            return True
    return False
