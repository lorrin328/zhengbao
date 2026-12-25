"""指标公式集中地：前端不得重复实现。"""
from typing import Optional

PP = "pp"


def safe_divide(num: Optional[float], den: Optional[float], default=None):
    """分母为 0 / None 时返回 default（默认 None，表示不可计算）。"""
    if num is None or den is None or den == 0:
        return default
    return num / den


def rate(num: Optional[float], den: Optional[float], digits: int = 4) -> Optional[float]:
    v = safe_divide(num, den)
    return None if v is None else round(v, digits)


def yoy(cur: Optional[float], prev: Optional[float], digits: int = 4) -> Optional[float]:
    """同比 = 本期 / 去年同期 - 1；去年同期为 0/缺失时不可计算。"""
    if cur is None or prev is None or prev == 0:
        return None
    return round(cur / prev - 1, digits)


def pp_diff(cur: Optional[float], prev: Optional[float], digits: int = 4) -> Optional[float]:
    """比率类指标同比用百分点差（pp），不用相对增速。"""
    if cur is None or prev is None:
        return None
    return round((cur - prev) * 100, digits)


def fen_to_yuan(fen: Optional[float], digits: int = 2) -> Optional[float]:
    return None if fen is None else round(fen / 100.0, digits)


def fen_to_wan(fen: Optional[float], digits: int = 2) -> Optional[float]:
    return None if fen is None else round(fen / 1_000_000.0, digits)


def yuan_to_fen(yuan: float) -> int:
    return int(round(float(yuan) * 100))


def wan_to_fen(wan: float) -> int:
    return int(round(float(wan) * 1_000_000))
