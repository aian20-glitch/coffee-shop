"""Приёмка поставки в боте — короткий диалог.

1. Фото накладной → что должно было приехать (scan_line.expected).
2. Фото товара (одно или несколько) → что приехало на самом деле (scan_line.qty).
3. Сверка: где не видно или не сходится на глаз — вопрос с кнопками, по одному.
4. Итог → «Принять на склад» (autostock.confirm) → как разложить и что написать поставщику.

Порядок фото не важен: накладная и товар копятся в одном скане, пока он черновик.
Без накладной — просто черновик по фото товара, как раньше.

Поля строки: expected — по накладной (NULL — в накладной нет), photo = 0 — на фото товара
не видели, resolved = 1 — сотрудник уже ответил по строке.
"""
import json
from datetime import date

import autostock
import stock
from i18n import _, tr

EXACT = {"шт": 0, "г": 0.02, "мл": 0.02}  # сходится, если посчитано точно
ROUGH = 0.2  # оценка на глаз в пределах 20 % от накладной — верим накладной

# куда класть: начало названия → место; остальное — сухой склад
ZONES = [
    (("Молоко", "Сливки", "Чизкейк", "Сэндвич"), "❄️ Холодильник"),
    (("Круассан", "Маффин"), "🥐 Витрина"),
    (("Сироп",), "🍯 Бар"),
    (("Стаканчик",), "🥤 У кассы"),
]
DRY = "📦 Сухой склад"
ORDER = {"unknown": 0, "missing": 1, "rough": 2, "extra": 3, "short": 4, "over": 5, "plain": 6, "ok": 7}


# ---------- сверка ----------

def lines(conn, scan_id):
    return autostock.draft_lines(conn, scan_id)


def has_invoice(rows):
    return any(r["expected"] is not None for r in rows)


def settle(conn, scan_id):
    """Оценка на глаз близко к накладной — берём число из накладной, вопрос не нужен."""
    for r in lines(conn, scan_id):
        if (r["expected"] is not None and r["photo"] and not r["sure"] and not r["resolved"] and r["qty"] > 0
                and abs(r["qty"] - r["expected"]) <= ROUGH * r["expected"]):
            conn.execute("UPDATE scan_line SET qty = ?, sure = 1 WHERE line_id = ?", (r["expected"], r["id"]))


def kind(r, invoice):
    """unknown · plain (без накладной) · missing · extra · ok · rough · short · over."""
    if not r["ingredient_id"]:
        return "unknown"
    if not invoice:
        return "plain"
    if r["expected"] is None:
        return "extra"
    if not r["photo"]:
        return "missing"
    if abs(r["qty"] - r["expected"]) <= EXACT[r["unit"]] * r["expected"]:
        return "ok"
    if not r["sure"] and not r["resolved"]:
        return "rough"
    return "short" if r["qty"] < r["expected"] else "over"


def is_question(r, k):
    return k in ("unknown", "missing") or (k in ("extra", "rough") and not r["resolved"])


def _amt(r, value):
    return stock.amount(value, r["unit"])


def row_text(r, k):
    taken = not r["photo"] or r["qty"] > 0  # «не берём» / «не привезли» — срок уже не важен
    return _row_text(r, k) + (autostock.expires_text(r) if k != "unknown" and taken else "")


def _row_text(r, k):
    name = tr(r["name"]) if r["ingredient_id"] else f"«{r['seen'] or _('непонятный товар')}»"
    if k == "unknown":
        return f"❓ {name}"
    if k == "plain":
        if r["qty"] <= 0:
            return "↩︎ " + _("{name} — не берём", name=name)
        return f"• {name} — {'≈' if not r['sure'] else ''}{_amt(r, r['qty'])}"
    if k == "ok":
        return f"✅ {name} — {_amt(r, r['qty'])}"
    if k == "missing":
        return "❓ " + _("{name} — {exp} по накладной, на фото не вижу", name=name, exp=_amt(r, r["expected"]))
    if k == "rough":
        return "❓ " + _("{name} — на фото ≈{qty}, по накладной {exp}", name=name, qty=_amt(r, r["qty"]),
                        exp=_amt(r, r["expected"]))
    if k == "extra":
        if r["resolved"] and r["qty"] <= 0:
            return "↩︎ " + _("{name} — нет в накладной, не берём", name=name)
        mark = "➕" if r["resolved"] else "❓"
        return f"{mark} " + _("{name} — {qty}, нет в накладной", name=name, qty=_amt(r, r["qty"]))
    if r["qty"] <= 0:
        return "✖ " + _("{name} — не привезли ({exp} по накладной)", name=name, exp=_amt(r, r["expected"]))
    diff = r["qty"] - r["expected"]
    return ("➖ " if diff < 0 else "➕ ") + _("{name} — {qty} вместо {exp} ({sign}{diff})", name=name,
                                            qty=_amt(r, r["qty"]), exp=_amt(r, r["expected"]),
                                            sign="+" if diff > 0 else "−", diff=_amt(r, abs(diff)))


def question(r, k):
    """→ (текст, ряды кнопок). Кнопки: a:<line>:<inv|ok|none|del>, l:<line> — написать текстом."""
    lid, name = r["id"], tr(r["name"]) if r["ingredient_id"] else r["seen"] or _("непонятный товар")
    other = [(_("✏️ Другое количество"), f"l:{lid}")]
    if k == "expired":
        d = date.fromisoformat(r["expires"]).strftime("%d.%m.%Y")
        return (_("⚠️ {name}: на упаковке срок до {d} — он уже прошёл. Что делаем?", name=name, d=d),
                [[(_("Не принимать"), f"a:{lid}:none")],
                 [(_("✏️ Написать срок"), f"d:{lid}"), (_("Срока на упаковке нет"), f"a:{lid}:nodate")]])
    if k == "unknown":
        return (_("Что это: «{name}»?", name=name),
                [[(_("Не наше — убрать"), f"a:{lid}:del")], [(_("✏️ Написать, что это"), f"l:{lid}")]])
    exp = r["expected"] is not None and _amt(r, r["expected"])
    if k == "missing":
        return (_("{name}: в накладной {exp}, а на фото не вижу. Приехало?", name=name, exp=exp),
                [[(_("Да, {exp}", exp=exp), f"a:{lid}:inv"), (_("Не привезли"), f"a:{lid}:none")], other])
    if k == "rough":
        return (_("{name}: на фото ≈{qty}, в накладной {exp}. Сколько на самом деле?", name=name,
                  qty=_amt(r, r["qty"]), exp=exp),
                [[(_("{exp}, как в накладной", exp=exp), f"a:{lid}:inv")],
                 [(_("≈{qty}, как на фото", qty=_amt(r, r["qty"])), f"a:{lid}:ok")], other])
    return (_("{name} {qty} — этого нет в накладной. Принимаем?", name=name, qty=_amt(r, r["qty"])),
            [[(_("Принять"), f"a:{lid}:ok"), (_("Не берём"), f"a:{lid}:none")], other])


def answer(conn, line_id, choice):
    """Ответ кнопкой на вопрос по строке."""
    if choice == "del":
        conn.execute("DELETE FROM scan_line WHERE line_id = ?", (line_id,))
    elif choice == "inv":
        conn.execute("UPDATE scan_line SET qty = expected, sure = 1, photo = 1, resolved = 1 "
                     "WHERE line_id = ? AND expected IS NOT NULL", (line_id,))
    elif choice == "ok":
        conn.execute("UPDATE scan_line SET sure = 1, resolved = 1 WHERE line_id = ?", (line_id,))
    elif choice == "nodate":  # срок прочитали неверно — на упаковке его нет
        conn.execute("UPDATE scan_line SET expires = NULL WHERE line_id = ?", (line_id,))
    elif choice == "none":
        conn.execute("UPDATE scan_line SET qty = 0, sure = 1, photo = 1, resolved = 1 WHERE line_id = ?",
                     (line_id,))


def all_as_invoice(conn, scan_id):
    """«Всё приехало по накладной» — чего не видели на фото, считаем приехавшим."""
    conn.execute("UPDATE scan_line SET qty = expected, sure = 1, photo = 1, resolved = 1 "
                 "WHERE scan_id = ? AND photo = 0 AND expected IS NOT NULL AND ingredient_id IS NOT NULL",
                 (scan_id,))


# ---------- карточка приёмки в чате ----------

def card(conn, scan_id):
    """Одно сообщение на всю приёмку. → (текст, ряды кнопок [(подпись, callback)])."""
    settle(conn, scan_id)
    rows = lines(conn, scan_id)
    invoice = has_invoice(rows)
    seen_goods = any(r["photo"] for r in rows)
    last = json.loads(conn.execute("SELECT result FROM scan WHERE scan_id = ?",
                                   (scan_id,)).fetchone()[0] or "{}").get("last", {})
    note = _("На последнем фото товаров со склада не нашёл.") + "\n\n" if last and not last.get("items") else ""
    cancel = ("✖", f"x:{scan_id}")

    if invoice and not seen_goods:  # пока только накладная
        listed = [f"• {tr(r['name'])} — {_amt(r, r['expected'])}" if r["ingredient_id"] else row_text(r, "unknown")
                  for r in rows]
        text = (note + _("Накладная №{id}:", id=scan_id) + "\n" + "\n".join(listed) + "\n\n"
                + _("Теперь пришлите фото товара — сверю с накладной. Можно несколько фото."))
        return text, [[(_("✅ Всё приехало по накладной"), f"s:{scan_id}")], [cancel]]

    kinds = sorted(((r, kind(r, invoice)) for r in rows), key=lambda x: ORDER[x[1]])
    head = _("Приёмка №{id} · сверка с накладной", id=scan_id) if invoice else _("Поставка №{id}", id=scan_id)
    if not rows:
        return note + head + _(": ничего со склада не нашёл."), [[cancel]]
    body = "\n".join(row_text(r, k) for r, k in kinds)
    text = note + head + ":\n" + body

    asks = [(r, k) for r, k in kinds if is_question(r, k)]
    # истёкший срок спрашиваем сразу после «что это?», до количеств
    late = [(r, "expired") for r, k in kinds if k != "unknown" and autostock.expired(r)]
    n = sum(1 for _r, k in asks if k == "unknown")
    asks = asks[:n] + late + asks[n:]
    if asks:
        q, buttons = question(*asks[0])
        text += "\n\n" + q
        if len(asks) > 1:
            text += "\n" + _("Осталось вопросов: {n}", n=len(asks))
        if invoice:
            text += "\n" + _("Или пришлите ещё фото товара.")
        return text, buttons + [[cancel]]

    if invoice:
        off = sum(1 for _r, k in kinds if k != "ok")
        text += "\n\n" + (_("Всё сходится с накладной.") if not off else
                          _("Расхождений: {n}. Принять на склад то, что приехало?", n=off))
    else:
        text += "\n\n" + _("Есть накладная? Пришлите фото — сверю.")
    return text, [[(_("✅ Принять на склад"), f"c:{scan_id}")],
                  [(_("✏️ Изменить"), f"e:{scan_id}"), cancel]]


def label(r):
    """Подпись кнопки строки в списке «Что поправить?»."""
    name = tr(r["name"]) if r["ingredient_id"] else r["seen"] or _("непонятный товар")
    qty = _amt(r, r["qty"] if r["photo"] else r["expected"]) if r["unit"] else ""
    return f"✏️ {name} {qty}".strip()[:40]


# ---------- после «Принять на склад» ----------

def _short(d):
    return date.fromisoformat(d).strftime("%d.%m")


def zone(name, shelf_days):
    for prefixes, place in ZONES:
        if name.startswith(prefixes):
            return place
    return "❄️ Холодильник" if shelf_days and shelf_days <= 14 else DRY


def placement(conn, scan_id):
    """Как разложить принятое: по местам, и что ставить вперёд (FIFO — сначала уходит то, что раньше испортится)."""
    got = conn.execute(
        "SELECT m.ingredient_id, g.name, g.unit, g.stock, g.shelf_days, SUM(m.amount) FROM stock_move m "
        "JOIN ingredient g ON g.ingredient_id = m.ingredient_id "
        "WHERE m.scan_id = ? GROUP BY m.ingredient_id HAVING SUM(m.amount) > 0 ORDER BY g.name",
        (scan_id,)).fetchall()
    places = {}
    for ing, name, unit, have, shelf, qty in got:
        new = conn.execute("SELECT MIN(expires_at) FROM stock_lot WHERE scan_id = ? AND ingredient_id = ?",
                           (scan_id, ing)).fetchone()[0]
        old, old_qty = conn.execute(
            "SELECT MIN(expires_at), COALESCE(SUM(qty_left), 0) FROM stock_lot "
            "WHERE ingredient_id = ? AND qty_left > 0 AND (scan_id IS NULL OR scan_id != ?)",
            (ing, scan_id)).fetchone()
        line = f"• {tr(name)} {stock.amount(qty, unit)}"
        if have - qty > 1e-6 and (new or old):  # уже что-то лежало, и у товара есть срок
            if new and old and new < old:
                line += " — " + _("вперёд: срок раньше, до {d}", d=_short(new))
            else:
                line += " — " + (_("назад, вперёд старое (до {d})", d=_short(old)) if old
                                 else _("назад, вперёд старое"))
        places.setdefault(zone(name, shelf), []).append(line)
    if not places:
        return ""
    order = [p for _p, p in ZONES] + [DRY]
    return _("Как разложить:") + "\n" + "\n".join(
        f"{_(place)}\n" + "\n".join(items)
        for place, items in sorted(places.items(), key=lambda x: order.index(x[0]) if x[0] in order else 99))


def claims(conn, scan_id):
    """Расхождения с накладной — по сообщению на поставщика, чтобы переслать как есть."""
    rows = lines(conn, scan_id)
    if not has_invoice(rows):
        return []
    who = dict(conn.execute("SELECT g.ingredient_id, s.name FROM ingredient g "
                            "JOIN supplier s ON s.supplier_id = g.supplier_id"))
    out = {}
    for r in rows:
        k = kind(r, True)
        if k in ("ok", "unknown"):
            continue
        name, exp = tr(r["name"]), r["expected"]
        if k == "extra":
            text = (_("{name}: нет в накладной — не приняли, заберите", name=name) if r["qty"] <= 0 else
                    _("{name}: нет в накладной, привезли {qty} — приняли, добавьте в счёт", name=name,
                      qty=_amt(r, r["qty"])))
        elif r["qty"] <= 0:
            text = _("{name}: по накладной {exp}, не привезли", name=name, exp=_amt(r, exp))
        else:
            diff = r["qty"] - exp
            text = _("{name}: по накладной {exp}, приехало {qty} ({sign}{diff})", name=name, exp=_amt(r, exp),
                     qty=_amt(r, r["qty"]), sign="+" if diff > 0 else "−", diff=_amt(r, abs(diff)))
        out.setdefault(who.get(r["ingredient_id"], ""), []).append(f"— {text}")
    today = date.today().strftime("%d.%m.%Y")
    return [f"📨 {tr(name) or _('Поставщику')}\n\n"
            + _("Здравствуйте! По поставке {d} есть расхождения с накладной:", d=today) + "\n"
            + "\n".join(items) + "\n" + _("Пожалуйста, скорректируйте счёт или довезите. Спасибо!")
            for name, items in out.items()]
