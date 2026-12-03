"""PDF-отчёт для бухгалтерии: 10 заказов одним файлом. Простой документ: чёрный текст и таблицы."""
from fpdf import FPDF
from fpdf.fonts import FontFace

from common import money as _money

FONT = "/System/Library/Fonts/Supplemental/Arial.ttf"
FONT_BOLD = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"


def money(value):
    return _money(value).replace("₸", "тг")  # в Arial нет знака тенге


def build(head, orders, by_product, consumption):
    """head = (id, created_at, count, revenue); consumption = [(название, «сколько»)]."""
    report_id, created_at, count, revenue = head
    pdf = FPDF(format="A4")
    pdf.set_margins(16, 16, 16)
    pdf.set_auto_page_break(True, 16)
    pdf.add_font("Arial", "", FONT)
    pdf.add_font("Arial", "B", FONT_BOLD)
    pdf.set_title(f"Отчёт №{report_id}")
    pdf.add_page()

    def line(value, size=10, style=""):
        pdf.set_font("Arial", style, size)
        pdf.cell(0, 6, value, new_x="LMARGIN", new_y="NEXT")

    dates = [o["created_at"] for o in orders]
    period = f"{min(dates)} — {max(dates)}" if dates else created_at
    line(f"Отчёт для бухгалтерии №{report_id}", 14, "B")
    pdf.ln(2)
    line(f"Период: {period}")
    line(f"Сформирован: {created_at}")
    line(f"Заказов: {count}")
    line(f"Выручка: {money(revenue)}")
    line(f"Средний чек: {money(revenue / count if count else 0)}")
    pdf.ln(4)

    def table(title, headers, widths, rows, aligns):
        line(title, 11, "B")
        pdf.ln(1)
        pdf.set_font("Arial", "", 9.5)
        with pdf.table(col_widths=widths, text_align=aligns, line_height=5.5, padding=(1, 2),
                       headings_style=FontFace(emphasis="BOLD")) as t:
            for r in [headers, *rows]:
                row = t.row()
                for v in r:
                    row.cell(str(v))
        pdf.ln(5)

    table("По товарам", ["Товар", "Продано", "Сумма"], (60, 20, 25),
          [(n, q, money(s)) for n, q, s in by_product], ("LEFT", "RIGHT", "RIGHT"))

    table("Заказы", ["№", "Время", "Клиент", "Бариста", "Состав", "Сумма"],
          (10, 30, 28, 24, 58, 24),
          [(o["id"], o["created_at"], o["customer"], o["barista"],
            "\n".join(f"{it['qty']} × {it['name']}" + (f" ({it['options']})" if it["options"] else "")
                      for it in o["items"]),
            money(o["total"])) for o in orders],
          ("LEFT", "LEFT", "LEFT", "LEFT", "LEFT", "RIGHT"))

    if consumption:
        table("Расход склада", ["Ингредиент", "Списано"], (60, 30), consumption, ("LEFT", "RIGHT"))

    line(f"Итого выручка: {money(revenue)}", 11, "B")
    return bytes(pdf.output())
