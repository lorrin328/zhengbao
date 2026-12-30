"""产品官方分类表：优先读取 excel/产品分类.xlsx，缺省回退内置映射。

映射字段：产品名称 → (产品种类, 产品分类, 产品类型)。
业务报表导入时按产品名称精确命中官方口径；未收录产品回退启发式派生。
"""
from typing import Dict, Optional, Tuple

from openpyxl import load_workbook

from ..config import RESOURCE_PRODUCT_KEYWORDS
from .excel_pipeline import parse_product_category, parse_product_kind

# 内置快照（源自 excel/产品分类.xlsx，38 条）
BUILTIN_CATALOG: Dict[str, Tuple[str, str, str]] = {
    "太平爱守护2021医疗保险": ("固收型", "医疗险", "价值型"),
    "太平畅享无忧意外伤害保险": ("固收型", "意外险", "价值型"),
    "太平超e保2021医疗保险": ("固收型", "医疗险", "价值型"),
    "太平传世共享（尊享版）年金保险": ("固收型", "年金险", "价值型"),
    "太平传世一生2.0终身寿险": ("固收型", "杠杆寿", "价值型"),
    "太平传世一生A款终身寿险（分红型）": ("分红型", "杠杆寿", "价值型"),
    "太平福禄倍禧终身重大疾病保险": ("固收型", "重疾险", "价值型"),
    "太平福禄添禧重大疾病保险": ("固收型", "重疾险", "价值型"),
    "太平福禄娃终身重大疾病保险": ("固收型", "重疾险", "价值型"),
    "太平福满多（至尊版）两全保险（分红型）": ("分红型", "两全险", "资源型"),
    "太平福满多两全保险（分红型）": ("分红型", "两全险", "资源型"),
    "太平福满金生年金保险": ("固收型", "年金险", "价值型"),
    "太平福满满两全保险": ("固收型", "两全险", "价值型"),
    "太平广鑫壹号终身寿险": ("固收型", "杠杆寿", "价值型"),
    "太平鸿多多A款两全保险（分红型）": ("分红型", "个养", "价值型"),
    "太平鸿福金生终身寿险（分红型）": ("分红型", "增额寿", "价值型"),
    "太平鸿瑞金生A款终身寿险（分红型）": ("分红型", "增额寿", "价值型"),
    "太平鸿瑞金生B款终身寿险（分红型）": ("分红型", "增额寿", "价值型"),
    "太平鸿享金生2.0终身寿险（分红型）": ("分红型", "增额寿", "价值型"),
    "太平鸿享金生A款终身寿险（分红型）": ("分红型", "增额寿", "价值型"),
    "太平鸿享金生B款终身寿险（分红型）": ("分红型", "增额寿", "价值型"),
    "太平金生安康2.0终身重大疾病保险": ("固收型", "重疾险", "价值型"),
    "太平金禧年年终身寿险": ("固收型", "增额寿", "价值型"),
    "太平乐龄金生A款养老年金保险（分红型）": ("分红型", "年金险", "价值型"),
    "太平乐享金生2.0年金保险（分红型）": ("分红型", "年金险", "价值型"),
    "太平乐享金生A款年金保险（分红型）": ("分红型", "年金险", "价值型"),
    "太平乐享金生D款年金保险（分红型）": ("分红型", "年金险", "价值型"),
    "太平荣耀臻享账户终身寿险（万能型）": ("固收型", "万能险", "价值型"),
    "太平岁悦添富终身寿险": ("固收型", "增额寿", "价值型"),
    "太平岁悦长弘终身寿险（分红型）": ("分红型", "增额寿", "价值型"),
    "太平温暖相随意外伤害保险": ("固收型", "意外险", "价值型"),
    "太平鑫福金生年金保险": ("固收型", "年金险", "价值型"),
    "太平鑫禧年年终身寿险": ("固收型", "增额寿", "价值型"),
    "太平鑫享年年年金保险（分红型）": ("分红型", "年金险", "价值型"),
    "太平优享一生年金保险（分红型）": ("分红型", "年金险", "价值型"),
    "太平臻爱一生2.0终身寿险": ("固收型", "增额寿", "价值型"),
    "太平至尊恒享D款年金保险（分红型）": ("分红型", "年金险", "价值型"),
    "太平至尊鸿赢B款终身寿险（分红型）": ("分红型", "增额寿", "价值型"),
}


def load_product_catalog(path: Optional[str] = None) -> Dict[str, Tuple[str, str, str]]:
    """读取产品分类.xlsx（第 4 行表头、第 5 行起），异常时回退内置快照。"""
    from ..config import EXCEL_DIR
    import os
    p = path or str(EXCEL_DIR / "产品分类.xlsx")
    if not os.path.exists(p):
        return dict(BUILTIN_CATALOG)
    try:
        wb = load_workbook(p, read_only=True, data_only=True)
        try:
            rows = list(wb.active.iter_rows(values_only=True))
        finally:
            wb.close()
        if len(rows) < 5:
            return dict(BUILTIN_CATALOG)
        headers = [str(h).strip() if h is not None else "" for h in rows[3]]
        idx = {h: i for i, h in enumerate(headers) if h}
        need = ("产品名称", "产品种类", "产品分类", "产品类型")
        if not all(k in idx for k in need):
            return dict(BUILTIN_CATALOG)
        out = {}
        for r in rows[4:]:
            name = r[idx["产品名称"]] if idx["产品名称"] < len(r) else None
            if name is None or not str(name).strip():
                continue
            vals = []
            for k in need[1:]:
                i = idx[k]
                v = r[i] if i < len(r) else None
                vals.append(str(v).strip() if v is not None else "")
            out[str(name).strip()] = tuple(vals)
        return out or dict(BUILTIN_CATALOG)
    except Exception:
        return dict(BUILTIN_CATALOG)


def classify_product(product_name: str, product_design: str, raw_type: str,
                     catalog: Optional[Dict[str, Tuple[str, str, str]]] = None
                     ) -> Tuple[str, str, str]:
    """返回 (产品种类, 产品分类, 产品类型)：官方表精确命中优先，否则回退启发式。"""
    cat = catalog if catalog is not None else load_product_catalog()
    if product_name in cat:
        return cat[product_name]
    kind = parse_product_kind(product_design)
    category = parse_product_category(product_name, raw_type)
    value_type = "资源型" if any(k in product_name for k in RESOURCE_PRODUCT_KEYWORDS) else "价值型"
    return kind, category, value_type
