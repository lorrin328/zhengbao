"""费用台账导入模版生成（固定两层表头，20 列）。"""
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from ..config import STATIC_DIR
from ..validators.checks import EXPENSE_HEADERS_SUB, EXPENSE_HEADERS_TOP, EXPENSE_NOTES

TEMPLATE_NAME = "费用台账导入模版.xlsx"
TEMPLATE_DIR = STATIC_DIR.parent / "templates"
TEMPLATE_PATH = TEMPLATE_DIR / TEMPLATE_NAME

# 第 1 行分组表头合并区间（1-based 列号）
TOP_MERGES = [(1, 1), (2, 2), (3, 3), (4, 4), (5, 5), (6, 8), (9, 13),
              (14, 16), (17, 18), (19, 20)]

COLUMN_WIDTHS = [34, 11, 10, 10, 11,
                 10, 10, 10, 12, 12, 10, 10, 10,
                 10, 10, 10, 14, 14, 14, 14]
RATE_COLS = {4, 5, 6, 7, 8, 11, 12, 13, 14, 15, 16}
AMOUNT_COLS = {17, 18, 19, 20}
TEXT_COLS = {1, 2, 3, 9, 10}

THIN = Side(style="thin", color="B8C4D4")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD_FILL = PatternFill("solid", fgColor="1F4E79")
SUB_FILL = PatternFill("solid", fgColor="D9E2F3")
NOTE_FILL = PatternFill("solid", fgColor="FFF2CC")
HEAD_FONT = Font(name="微软雅黑", size=10, bold=True, color="FFFFFF")
SUB_FONT = Font(name="微软雅黑", size=10, bold=True, color="1F4E79")
BODY_FONT = Font(name="微软雅黑", size=10)
NOTE_FONT = Font(name="微软雅黑", size=9, color="7F6000")


def build_expense_template(path: Path = TEMPLATE_PATH, blank_rows: int = 20) -> Path:
    """生成标准费用台账导入模版。数据从第 3 行开始，空「产品名称」行自动忽略。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "费用台账"

    for c in range(1, 21):
        top = EXPENSE_HEADERS_TOP[c - 1]
        cell = ws.cell(1, c, top or None)
        cell.font = HEAD_FONT
        cell.fill = HEAD_FILL
        cell.border = BORDER
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        sub = EXPENSE_HEADERS_SUB[c - 1]
        cell2 = ws.cell(2, c, sub or None)
        cell2.font = SUB_FONT
        cell2.fill = SUB_FILL
        cell2.border = BORDER
        cell2.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(c)].width = COLUMN_WIDTHS[c - 1]

    for a, b in TOP_MERGES:
        if b > a:
            ws.merge_cells(start_row=1, start_column=a, end_row=1, end_column=b)
    for c in (1, 2, 3, 4, 5):
        ws.merge_cells(start_row=1, start_column=c, end_row=2, end_column=c)
    ws.row_dimensions[1].height = 30
    ws.row_dimensions[2].height = 24

    for r in range(3, 3 + blank_rows):
        for c in range(1, 21):
            cell = ws.cell(r, c)
            cell.font = BODY_FONT
            cell.border = BORDER
            cell.alignment = Alignment(horizontal="left" if c in (1, 9, 10) else "center",
                                       vertical="center")
            if c in RATE_COLS:
                cell.number_format = "0.00%"
            elif c in AMOUNT_COLS:
                cell.number_format = "#,##0.00"
            elif c in TEXT_COLS:
                cell.number_format = "@"
        ws.row_dimensions[r].height = 20

    note_row = 3 + blank_rows + 1
    for i, text in enumerate(EXPENSE_NOTES):
        ws.cell(note_row + i, 1, text).font = NOTE_FONT
        ws.cell(note_row + i, 1).fill = NOTE_FILL
    ws.cell(note_row + len(EXPENSE_NOTES), 1,
            "填报说明：第 3 行起逐「产品 × 缴费方式」填写；费用率填小数（如 0.0706），"
            "金额列单位为万元；时间与代码按文本填写；导入时以整表覆盖方式更新，空「产品名称」行与说明行自动忽略。"
            ).font = NOTE_FONT
    ws.freeze_panes = "D3"

    # 填报说明页
    guide = wb.create_sheet("填报说明")
    guide.column_dimensions["A"].width = 14
    guide.column_dimensions["B"].width = 26
    guide.column_dimensions["C"].width = 44
    guide.append(["列", "字段", "填写要求"])
    specs = [
        ("A", "产品名称", "与业务报表产品名称一致，必填；为空的行视为空行不导入"),
        ("B", "产品代码", "与业务报表产品代码一致，必填"),
        ("C", "缴费方式", "如 1 / 3 / 5 / 10 / 20 / 30 / 1P5 / 3P10，必填；与产品名+代码共同构成唯一键"),
        ("D", "总费用率", "小数，如 0.0706（展示 7.06%）"),
        ("E", "固定费用率", "小数，如 0.0166"),
        ("F-H", "变动费用率", "手续费率 / 薪酬激励 / 客服培训，小数"),
        ("I-J", "下发费用率·起止时间", "8 位日期文本，如 20270101；终止时间留空表示长期有效"),
        ("K-M", "下发费用率", "手续费率 / 薪酬激励 / 客服培训，小数"),
        ("N-P", "结余费用率", "手续费率 / 薪酬激励 / 客服培训，小数"),
        ("Q-R", "当前年月总公司结余费用（万元）", "薪酬激励 / 客服培训，单位万元；= 结余费用率 × 当月对应年化规保"),
        ("S-T", "年总公司结余费用（万元）", "薪酬激励 / 客服培训，单位万元；按自然月结余费用之和"),
    ]
    for row in specs:
        guide.append(list(row))
    for cell in guide[1]:
        cell.font = HEAD_FONT
        cell.fill = HEAD_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")
    for row in guide.iter_rows(min_row=2):
        for cell in row:
            cell.font = BODY_FONT
            cell.border = BORDER
            cell.alignment = Alignment(vertical="center", wrap_text=True)
    for i, text in enumerate(EXPENSE_NOTES):
        guide.cell(len(specs) + 3 + i, 1, text).font = NOTE_FONT

    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(path))
    return path


if __name__ == "__main__":
    print(build_expense_template())
