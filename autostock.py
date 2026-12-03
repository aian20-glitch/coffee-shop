"""Автосклад — чтобы поставки и списания не вводить руками.

* Фото поставки или полки → модель сама решает, что это и сколько → черновик «Молоко миндальное — 6 л».
  Сотрудник жмёт «Подтвердить» (или правит строку) — и только тогда склад меняется.
* Просрочка: партии со сроком годности списываются сами, когда срок прошёл.
* Автозаявка: прогноз по дням недели → заказ каждому поставщику к его дню доставки (logistics.py).
"""
import json
import os
import re
import threading
import time
from datetime import date

import logistics
import stock
import vision
from i18n import NAMES, _, pick, tr
from common import connect

HERE = os.path.dirname(os.path.abspath(__file__))
SCANS = os.path.join(HERE, "static", "scans")

COUNT_TOLERANCE = {"шт": 0, "г": 0.10, "мл": 0.10}  # на глаз по фото граммы точно не посчитать


# ---------- фото → черновик ----------

def process(data, filename, mode, source, scan_id=None):
    """Распознать фото и сохранить черновик. → scan_id. Склад не меняется до confirm().

    scan_id — дописать фото в открытую приёмку (receiving.py): накладная заполняет «по накладной»,
    фото товара — «приехало». Бросает vision.VisionError, если фото не разобрать.
    """
    image, mime = vision.prepare(data, filename)
    new = scan_id is None
    with connect() as conn:
        ingredients = conn.execute("SELECT ingredient_id, name, unit FROM ingredient ORDER BY name").fetchall()
        if new:
            scan_id = conn.execute(
                "INSERT INTO scan (created_at, mode, source, status) VALUES (?, ?, ?, 'pending')",
                (stock.now(), mode, source)).lastrowid
        photos = json.loads(conn.execute("SELECT result FROM scan WHERE scan_id = ?",
                                         (scan_id,)).fetchone()[0] or "{}").get("photos", [])
        path = f"scans/{scan_id}.jpg" if new else f"scans/{scan_id}-{len(photos) + 1}.jpg"
        os.makedirs(SCANS, exist_ok=True)
        with open(os.path.join(HERE, "static", path), "wb") as f:
            f.write(image)
        if new:
            conn.execute("UPDATE scan SET image = ? WHERE scan_id = ?", (path, scan_id))

    try:  # запрос к модели — вне транзакции, он идёт секунды
        who, result = vision.recognize(image, mime, mode, [(n, u) for _, n, u in ingredients],
                                       date.today().isoformat())
    except vision.VisionError as e:
        if new:  # открытую приёмку не роняем из-за одного плохого фото
            with connect() as conn:
                conn.execute("UPDATE scan SET status = 'error', result = ? WHERE scan_id = ?",
                             (json.dumps({"error": str(e)}, ensure_ascii=False), scan_id))
        raise

    known = {name.lower(): ing for ing, name, _ in ingredients}
    lines = {}
    for it in result.get("items", []):
        if it.get("not_ours"):
            continue
        ing = known.get((it.get("ingredient") or "").strip().lower())
        seen = (it.get("seen_as") or "").strip()
        key = ing or f"?{seen}"
        line = lines.setdefault(key, {"ing": ing, "qty": 0, "sure": True, "expires": None, "seen": [],
                                      "seen_en": []})
        line["qty"] += max(float(it.get("qty") or 0), 0)
        line["sure"] = line["sure"] and bool(it.get("qty_sure")) and float(it.get("confidence") or 0) >= 0.7
        line["seen"].append(seen)
        line["seen_en"].append((it.get("seen_as_en") or "").strip())
        line["expires"] = _earliest(line["expires"], _valid_date(it.get("expires", "")))
    doc = mode == "supply" and bool(result.get("document"))
    with connect() as conn:
        for line in lines.values():
            _merge_line(conn, scan_id, line, doc)
        data = json.loads(conn.execute("SELECT result FROM scan WHERE scan_id = ?",
                                       (scan_id,)).fetchone()[0] or "{}")
        data.update(comment=result.get("comment", ""), comment_en=result.get("comment_en", ""), photos=photos + [path],
                    last={"document": doc, "items": len(lines)})
        conn.execute("UPDATE scan SET provider = ?, status = 'draft', result = ? WHERE scan_id = ?",
                     (who, json.dumps(data, ensure_ascii=False), scan_id))
    return scan_id


def _merge_line(conn, scan_id, line, doc):
    """Строка с фото → в черновик. Накладная пишет в expected, фото товара — в qty (одинаковое складываем)."""
    seen = "; ".join(s for s in line["seen"] if s)
    seen_en = "; ".join(s for s in line["seen_en"] if s)
    row = line["ing"] and conn.execute(
        "SELECT line_id, qty, sure, photo, expires, seen, seen_en FROM scan_line "
        "WHERE scan_id = ? AND ingredient_id = ?", (scan_id, line["ing"])).fetchone()
    if not row:
        conn.execute("INSERT INTO scan_line (scan_id, ingredient_id, qty, sure, expires, seen, seen_en, expected, "
                     "photo) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (scan_id, line["ing"], 0 if doc else line["qty"], int(line["sure"] and not doc),
                      line["expires"], seen, seen_en, line["qty"] if doc else None, int(not doc)))
        return
    line_id, qty, sure, photo, expires, old_seen, old_en = row
    expires = _earliest(expires, line["expires"])
    if doc:
        conn.execute("UPDATE scan_line SET expected = COALESCE(expected, 0) + ?, expires = ? WHERE line_id = ?",
                     (line["qty"], expires, line_id))
        return
    qty, sure = (qty + line["qty"], sure and line["sure"]) if photo else (line["qty"], line["sure"])
    conn.execute("UPDATE scan_line SET qty = ?, sure = ?, photo = 1, resolved = 0, expires = ?, seen = ?, "
                 "seen_en = ? WHERE line_id = ?",
                 (qty, int(sure), expires, "; ".join(s for s in (old_seen, seen) if s),
                  "; ".join(s for s in (old_en, seen_en) if s), line_id))


def _earliest(a, b):
    return min(d for d in (a, b) if d) if a or b else None


def _valid_date(text):
    try:
        return date.fromisoformat(text.strip()).isoformat()
    except (ValueError, AttributeError):
        return None


def draft_lines(conn, scan_id):
    return [{"id": lid, "ingredient_id": ing, "name": name, "unit": unit, "qty": qty, "sure": bool(sure),
             "expires": exp, "seen": pick(seen, seen_en), "seen_ru": seen, "seen_en": seen_en, "have": have, "expected": expected, "photo": bool(photo),
             "resolved": bool(resolved)}
            for lid, ing, name, unit, qty, sure, exp, seen, seen_en, have, expected, photo, resolved in conn.execute(
                "SELECT l.line_id, l.ingredient_id, g.name, g.unit, l.qty, l.sure, l.expires, l.seen, l.seen_en, "
                "g.stock, "
                "l.expected, l.photo, l.resolved "
                "FROM scan_line l LEFT JOIN ingredient g ON g.ingredient_id = l.ingredient_id "
                "WHERE l.scan_id = ? ORDER BY l.line_id", (scan_id,)).fetchall()]


def expired(line):
    """Срок с упаковки уже прошёл, а товар собираемся принять."""
    left = line["qty"] if line["photo"] else (line["expected"] or 0)
    return bool(line["ingredient_id"] and line["expires"] and left > 0
                and line["expires"] < date.today().isoformat())


def expires_text(line):
    """« · до 01.06.2027» или « · ⚠️ срок истёк 27.05.2025», пусто — срока нет."""
    if not line["expires"]:
        return ""
    d = date.fromisoformat(line["expires"]).strftime("%d.%m.%Y")
    return " · " + (_("⚠️ срок истёк {d}", d=d) if expired(line) else _("до {d}", d=d))


def line_text(line, mode):
    """«Молоко миндальное — 6 л», «≈» — модель не уверена, «❓» — не поняла, что это."""
    if not line["ingredient_id"]:
        return f"❓ {line['seen'] or _('непонятный товар')}"
    if not line["photo"]:  # только из накладной
        return f"{tr(line['name'])} — " + _("{qty} по накладной", qty=stock.amount(line['expected'], line['unit']))
    text = f"{tr(line['name'])} — {'≈' if not line['sure'] else ''}{stock.amount(line['qty'], line['unit'])}"
    if mode == "count":
        text += _(" (по складу {have})", have=stock.amount(line['have'], line['unit']))
    return text + expires_text(line)


def draft_text(conn, scan_id):
    mode = conn.execute("SELECT mode FROM scan WHERE scan_id = ?", (scan_id,)).fetchone()[0]
    lines = draft_lines(conn, scan_id)
    head = _("Поставка №{id}", id=scan_id) if mode == "supply" else _("Пересчёт №{id}", id=scan_id)
    if not lines:
        return head + _(": ничего со склада не нашёл.")
    return head + ":\n" + "\n".join(f"• {line_text(l, mode)}" for l in lines)


DATE_RE = re.compile(r"(?<!\d)(\d{1,2})[./-](\d{1,2})[./-](\d{2}|\d{4})(?!\d)|(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
DATE_WORDS = re.compile(r"\b(годен|годна|срок|до|best|before|exp|expires|until)\b[:.]?", re.I)
NO_DATE = {"нет", "без срока", "срока нет", "нет срока", "no", "none", "no date", "-"}


def parse_date(text):
    """«до 01.06.2027», «1/6/27», «2027-06-01» → ('2027-06-01', текст без даты); нет даты → (None, текст).
    Неверная дата → (False, текст)."""
    m = DATE_RE.search(text)
    if not m:
        return None, text
    if m.group(4):
        y, mo, d = int(m.group(4)), int(m.group(5)), int(m.group(6))
    else:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        y += 2000 if y < 100 else 0
    rest = DATE_WORDS.sub(" ", text[:m.start()] + " " + text[m.end():]).strip()
    try:
        return date(y, mo, d).isoformat(), rest
    except ValueError:
        return False, rest


def set_expires(conn, line_id, expires):
    conn.execute("UPDATE scan_line SET expires = ? WHERE line_id = ?", (expires, line_id))


def set_line(conn, line_id, ingredient_id=None, qty=None):
    """Правка строки черновика. qty = 0 в поставке — убрать строку (из накладной — «не привезли»)."""
    mode, expected = conn.execute("SELECT s.mode, l.expected FROM scan_line l JOIN scan s ON s.scan_id = l.scan_id "
                                  "WHERE l.line_id = ?", (line_id,)).fetchone()
    if qty is not None and qty <= 0 and mode == "supply" and expected is None:
        conn.execute("DELETE FROM scan_line WHERE line_id = ?", (line_id,))
        return
    if ingredient_id:
        conn.execute("UPDATE scan_line SET ingredient_id = ?, resolved = 1 WHERE line_id = ?",
                     (ingredient_id, line_id))
    if qty is not None:
        conn.execute("UPDATE scan_line SET qty = ?, sure = 1, photo = 1, resolved = 1 WHERE line_id = ?",
                     (max(qty, 0), line_id))


def confirm(conn, scan_id):
    """Проводит черновик по складу. → короткий итог или None, если уже проведён."""
    row = conn.execute("SELECT mode, status, result FROM scan WHERE scan_id = ?", (scan_id,)).fetchone()
    if not row or row[1] != "draft":
        return None
    mode, data = row[0], json.loads(row[2] or "{}")
    applied, skipped = [], []
    for line in draft_lines(conn, scan_id):
        if mode == "supply" and (not line["photo"] or line["qty"] <= 0):
            continue  # не привезли или не берём — это уже в итоге приёмки
        if not line["ingredient_id"]:
            skipped.append({"seen": line["seen_ru"], "seen_en": line["seen_en"], "why": "не понял, что это"})
            continue
        done = apply_one(conn, scan_id, mode, line["ingredient_id"], line["qty"], line["expires"])
        (applied if "delta" in done else skipped).append(done)
    data.update(applied=applied, skipped=skipped)
    conn.execute("UPDATE scan SET status = 'applied', result = ? WHERE scan_id = ?",
                 (json.dumps(data, ensure_ascii=False), scan_id))
    changes = changes_text(applied)
    text = f"✅ №{scan_id}: " + (changes or (_("расхождений нет") if mode == "count" else _("ничего не принято")))
    if skipped:
        text += "\n" + _("Не принято: ") + ", ".join(f"{skipped_text(k)}" for k in skipped)
    return text


def apply_one(conn, scan_id, mode, ing, qty, expires=None):
    """Проводит одну позицию. → запись для «принято» (есть delta) или «не принято» (есть why)."""
    name, unit, have = conn.execute("SELECT name, unit, stock FROM ingredient WHERE ingredient_id = ?",
                                    (ing,)).fetchone()
    if mode == "supply":
        if qty <= 0:
            return {"seen": name, "why": "количество 0"}
        if expires and expires < date.today().isoformat():
            return {"seen": name, "why": "срок годности уже прошёл", "date": expires}
        stock.supply(conn, ing, qty, f"поставка по фото №{scan_id}", expires, scan_id)
        return {"name": name, "unit": unit, "delta": qty, "expires": expires}
    diff = qty - have
    if abs(diff) <= max(COUNT_TOLERANCE[unit] * have, 1e-6):
        return {"name": name, "unit": unit, "delta": 0, "counted": qty}
    note = f"пересчёт по фото №{scan_id}: " + ("недостача" if diff < 0 else "излишек")
    stock.supply(conn, ing, diff, note, scan_id=scan_id, lot=False)
    return {"name": name, "unit": unit, "delta": diff, "counted": qty}


def skipped_text(k):
    """«миндальное молоко — срок годности уже прошёл (2026-11-01)» на текущем языке."""
    why = _(k["why"]) + (f" ({k['date']})" if k.get("date") else "")
    return f"{tr(pick(k['seen'], k.get('seen_en')))} — {why}"


def changes_text(applied):
    return ", ".join(f"{tr(a['name']).lower()} {'+' if a['delta'] > 0 else '−'}{stock.amount(abs(a['delta']), a['unit'])}"
                     for a in applied if a["delta"])


def undo(conn, scan_id):
    """Отменяет проведённое фото или выбрасывает черновик."""
    status = conn.execute("SELECT status FROM scan WHERE scan_id = ?", (scan_id,)).fetchone()
    if status == ("draft",):
        conn.execute("UPDATE scan SET status = 'undone' WHERE scan_id = ?", (scan_id,))
        return True
    if status != ("applied",):
        return False
    conn.execute("UPDATE stock_lot SET qty_left = 0 WHERE scan_id = ?", (scan_id,))
    for ing, delta in conn.execute("SELECT ingredient_id, -SUM(amount) FROM stock_move "
                                   "WHERE scan_id = ? GROUP BY ingredient_id", (scan_id,)).fetchall():
        have = conn.execute("SELECT stock FROM ingredient WHERE ingredient_id = ?", (ing,)).fetchone()[0]
        delta = max(delta, -have)
        if abs(delta) > 1e-9:
            stock.supply(conn, ing, delta, f"отмена фото №{scan_id}", lot=False)
    conn.execute("UPDATE scan SET status = 'undone' WHERE scan_id = ?", (scan_id,))
    return True


# ---------- правка строки текстом ----------

UNITS_IN = {"л": ("мл", 1000), "литр": ("мл", 1000), "мл": ("мл", 1), "кг": ("г", 1000), "г": ("г", 1),
            "гр": ("г", 1), "шт": ("шт", 1), "штук": ("шт", 1), "штуки": ("шт", 1), "штука": ("шт", 1),
            "l": ("мл", 1000), "ml": ("мл", 1), "kg": ("г", 1000), "g": ("г", 1), "pcs": ("шт", 1),
            "pc": ("шт", 1)}
AMOUNT_RE = re.compile(
    r"^\s*(\d+(?:[.,]\d+)?)\s*(?:(?:x|х|×|\*|по)\s*(\d+(?:[.,]\d+)?))?\s*([а-яa-z]*)\.?\s*$")
EXAMPLE = {"мл": "6 л", "г": "2 кг", "шт": "12"}
EXAMPLE_EN = {"мл": "6 l", "г": "2 kg", "шт": "12"}


def example(unit):
    return (EXAMPLE_EN if _("мл") == "ml" else EXAMPLE)[unit]


def parse_amount(text, unit):
    """«12 по 1 л» → 12000 (для мл), «6 л» → 6000, «500 г» → 500, «12» → 12 (для шт), «0» → 0.

    → (число в единице склада, None) или (None, подсказка).
    """
    m = AMOUNT_RE.match(text.lower().replace("литров", "л").replace("литра", "л"))
    if not m:
        return None, _("Не понял. Пример: {ex}", ex=example(unit))
    a, b, word = float(m.group(1).replace(",", ".")), m.group(2), m.group(3)
    total = a * float(b.replace(",", ".")) if b else a
    if not word:
        if unit == "шт" or total == 0:
            return total, None
        return None, _("С единицей, пример: {ex}", ex=example(unit))
    base, factor = UNITS_IN.get(word, (None, None))
    if base != unit:
        return None, _("Считаем в «{unit}», пример: {ex}", unit=_(unit), ex=example(unit))
    return total * factor, None


def find_ingredient(conn, text):
    """Ингредиент по тому, что написал сотрудник («миндальное»). → id или None, если не однозначно."""
    t = text.strip().lower()
    if not t:
        return None
    rows = conn.execute("SELECT ingredient_id, name FROM ingredient").fetchall()
    names = [(i, f"{n} {NAMES.get(n, '')}".lower()) for i, n in rows]  # «almond» тоже найдёт
    exact = [i for i, n in rows if t in (n.lower(), NAMES.get(n, "").lower())]
    if exact:
        return exact[0]
    words = t.split()
    part = [i for i, n in names if all(w[:5] in n for w in words)]  # «миндальное» → «Молоко миндальное»
    return part[0] if len(part) == 1 else None


def edit_line(conn, line_id, text):
    """«6 л», «миндальное 6 л», «0», «до 01.06.2027», «нет» (срока нет). → None, если всё ок, иначе подсказка."""
    if text.strip().lower() in NO_DATE:
        set_expires(conn, line_id, None)
        return None
    expires, text = parse_date(text)
    if expires is False:
        return _("Не понял дату. Пример: 01.06.2027")
    if expires:
        set_expires(conn, line_id, expires)
        if not text.strip():
            return None
    ing, unit = conn.execute("SELECT l.ingredient_id, g.unit FROM scan_line l "
                             "LEFT JOIN ingredient g ON g.ingredient_id = l.ingredient_id WHERE l.line_id = ?",
                             (line_id,)).fetchone()
    m = re.search(r"\d", text)
    name, amount = (text[:m.start()], text[m.start():]) if m else (text, "")
    if name.strip():
        ing = find_ingredient(conn, name)
        if not ing:
            return _("Не нашёл такой товар на складе")
        unit = conn.execute("SELECT unit FROM ingredient WHERE ingredient_id = ?", (ing,)).fetchone()[0]
    if not ing:
        return _("Напишите название и количество, пример: миндальное 6 л")
    qty = None
    if amount:
        qty, error = parse_amount(amount, unit)
        if error:
            return error
    set_line(conn, line_id, ingredient_id=ing, qty=qty)
    return None


# ---------- для страниц и API ----------

SCAN_COLS = "scan_id, created_at, mode, source, image, provider, status, result"


def _scan(conn, row):
    scan_id, at, mode, source, image, who, status, result = row
    data = json.loads(result or "{}")
    return {"id": scan_id, "at": at, "mode": mode, "source": source, "image": image,
            "provider": who, "status": status, "error": data.get("error"),
            "applied": [a for a in data.get("applied", []) if a["delta"]],
            "same": sum(1 for a in data.get("applied", []) if not a["delta"]),
            "skipped": data.get("skipped", []),
            "skipped_text": [skipped_text(k) for k in data.get("skipped", [])], "comment": pick(data.get("comment", ""), data.get("comment_en")),
            "draft": [line_text(l, mode) for l in draft_lines(conn, scan_id)] if status == "draft" else []}


def get_scan(conn, scan_id):
    row = conn.execute(f"SELECT {SCAN_COLS} FROM scan WHERE scan_id = ?", (scan_id,)).fetchone()
    return row and _scan(conn, row)


def recent_scans(conn, limit=6):
    return [_scan(conn, r) for r in conn.execute(
        f"SELECT {SCAN_COLS} FROM scan ORDER BY scan_id DESC LIMIT ?", (limit,)).fetchall()]


# ---------- прогноз и автозаявка ----------

def plan(conn):
    """По каждому ингредиенту: прогноз, на сколько хватит, срок, поставщик и заказ к его ближайшей доставке."""
    return logistics.plan(conn)


def supplier_text(rows):
    """Заявка одному поставщику к дню доставки."""
    first = rows[0]
    when = first["delivery"].strftime("%d.%m.%Y") if first.get("delivery") else ""
    lines = [f"— {tr(r['name'])}: {stock.amount(r['order'], r['unit'])}" for r in rows]
    return (_("Здравствуйте! Заявка от кофейни на поставку {when}:", when=when) + "\n"
            + "\n".join(lines) + "\n" + _("Спасибо!"))


def orders_by_supplier(conn):
    """[(поставщик, текст заявки)] — по одной заявке на ближайшую доставку каждого поставщика."""
    out = []
    for d in logistics.deliveries(conn):
        if d["items"]:
            out.append((d["supplier"], supplier_text(d["items"])))
    return out


# ---------- фоновая работа: списание просрочки ----------

def _loop():
    while True:
        try:
            with connect() as conn:
                conn.execute("BEGIN IMMEDIATE")  # заказы с сайта и кассы пишут в те же партии
                for name, qty, unit in stock.expire(conn):
                    print(f"[автосклад] просрочено и списано: {name.lower()} {stock.amount(qty, unit)}",
                          flush=True)
        except Exception as e:  # noqa: BLE001 — фоновый поток не должен падать
            print(f"[автосклад] ошибка: {e}", flush=True)
        time.sleep(60)


def start():
    threading.Thread(target=_loop, name="autostock", daemon=True).start()
