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

# 费用台账固定表头（两层共 20 列，空字符串位置为合并单元格从属列，不校验具体值）
EXPENSE_HEADERS_TOP = [
    "产品名称", "产品代码", "缴费方式", "总费用率", "固定费用率",
    "变动费用率", "", "",
    "下发费用率", "", "", "", "",
    "结余费用率", "", "",
    "当前年月总公司结余费用（单位：万元）", "",
    "年总公司结余费用（单位：万元）", "",
]
EXPENSE_HEADERS_SUB = [
    "", "", "", "", "",
    "手续费率", "薪酬激励", "客服培训",
    "起始时间", "终止时间", "手续费率", "薪酬激励", "客服培训",
    "手续费率", "薪酬激励", "客服培训",
    "薪酬激励", "客服培训",
    "薪酬激励", "客服培训",
]
EXPENSE_NOTES = [
    "当前年月总公司结余费用中各产品各缴期薪酬激励费用=(该产品该缴期下总公司薪酬激励结余费用率*当月该产品该缴期对应的年化规保)之和",
    "当前年月总公司结余费用中各产品各缴期客服培训费用=（该产品该缴期下总公司客服培训结余费用率*当月该产品该缴期对应的年化规保）之和",
    "当年即按自然月结余费用之和",
]


def validate_headers(actual: List[str], expected: List[str], label: str) -> None:
    actual_clean = [str(x).strip() if x is not None else "" for x in actual]
    missing = [h for h in expected if h not in actual_clean]
    if missing:
        raise ValueError(f"{label}表头校验失败，缺少必填列：{', '.join(missing)}")


def validate_expense_headers(top: List[str], sub: List[str]) -> None:
    """按位置校验费用台账两层固定表头（兼容合并单元格产生的空位）。"""
    def clean(r):
        return [(str(x).strip() if x is not None else "") for x in r]
    t, s = clean(top), clean(sub)
    if len(t) < len(EXPENSE_HEADERS_TOP) or len(s) < len(EXPENSE_HEADERS_SUB):
        raise ValueError(
            f"费用台账表头校验失败：应为 {len(EXPENSE_HEADERS_TOP)} 列，实际 {max(len(t), len(s))} 列"
        )
    for idx, (exp, got) in enumerate(zip(EXPENSE_HEADERS_TOP, t)):
        if exp and got != exp:
            col = chr(ord("A") + idx) if idx < 26 else str(idx + 1)
            raise ValueError(f"费用台账表头校验失败：{col}1 应为「{exp}」，实际「{got}」")
    for idx, (exp, got) in enumerate(zip(EXPENSE_HEADERS_SUB, s)):
        if exp and got != exp:
            col = chr(ord("A") + idx) if idx < 26 else str(idx + 1)
            raise ValueError(f"费用台账表头校验失败：{col}2 应为「{exp}」，实际「{got}」")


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


def to_float(value, default=None):
    if value is None or value == "":
        return default
    if isinstance(value, str):
        s = value.strip()
        if s.endswith("%"):
            try:
                return float(s[:-1]) / 100.0
            except ValueError:
                return default
        value = s
    try:
        return float(value)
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
