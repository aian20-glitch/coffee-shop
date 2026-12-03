"""Логистика склада: прогноз спроса и график поставок.

* Прогноз — по дням недели: в пятницу пьют больше, чем во вторник. Считаем по последним 4 неделям.
* План поставок — заказ каждому поставщику только в его дни доставки и ровно на период до следующей,
  скоропорт — не больше, чем успеем продать до конца срока.
"""
import math
from datetime import date, timedelta

import stock

WINDOW = 28          # дней истории для прогноза
SAFETY_SHARE = 0.25       # страховой запас — четверть спроса до следующей поставки
MIN_SAFETY_DAYS = 0.5


def day(value):
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


# ---------- справочники ----------

def ingredients(conn):
    """{id: {name, unit, stock, low, shelf, price, pack, supplier}}"""
    fallback = conn.execute("SELECT supplier_id FROM supplier ORDER BY length(days), supplier_id").fetchone()
    return {ing: {"id": ing, "name": name, "unit": unit, "stock": have, "low": low, "shelf": shelf,
                  "price": price or 0, "pack": pack or stock.UNIT_PACK[unit],
                  "supplier": sup or (fallback and fallback[0])}
            for ing, name, unit, have, low, shelf, price, pack, sup in conn.execute(
                "SELECT ingredient_id, name, unit, stock, low_level, shelf_days, price, pack, supplier_id "
                "FROM ingredient")}


def suppliers(conn):
    return {sid: {"id": sid, "name": name, "km": km, "days": {int(d) for d in days.split(",") if d.strip()}}
            for sid, name, km, days in conn.execute("SELECT supplier_id, name, km, days FROM supplier")}


def value(ing, qty):
    """Стоимость количества в ₸ (цена за л / кг / шт)."""
    return qty / 1000 * ing["price"] if ing["unit"] in ("мл", "г") else qty * ing["price"]


def round_pack(qty, pack):
    return math.ceil(qty / pack - 1e-9) * pack if qty > 1e-9 else 0


# ---------- спрос ----------

def history(conn, start, end):
    """Сколько чего реально ушло по дням [start, end). → {date: {ingredient_id: amount}}"""
    rows = conn.execute(
        "SELECT substr(o.created_at, 1, 10), i.product_code, i.qty, i.sugar, i.syrup_id, i.topping_id, i.milk_id "
        "FROM order_item i JOIN orders o ON o.order_id = i.order_id "
        "WHERE o.created_at >= ? AND o.created_at < ?", (start.isoformat(), end.isoformat())).fetchall()
    by_day = {}
    for d, code, qty, sugar, syrup, topping, milk in rows:
        by_day.setdefault(d, []).append({"code": code, "qty": qty, "sugar": sugar, "syrup": syrup,
                                         "topping": topping, "milk": milk})
    out = {start + timedelta(days=k): {} for k in range((end - start).days)}
    for d, items in by_day.items():
        out[date.fromisoformat(d)] = stock.need(conn, items)
    return out


class Forecast:
    """Спрос по дням недели за последние WINDOW дней до today (сам today не входит)."""

    def __init__(self, hist, today, first_day=None):
        first_day = first_day or min((d for d, v in hist.items() if v), default=today)
        days = [today - timedelta(days=k) for k in range(1, WINDOW + 1)]
        days = [d for d in days if d in hist and d >= first_day]
        self.flat = self._mean([hist[d] for d in days])
        self.by_weekday = {}
        for wd in range(7):
            same = [hist[d] for d in days if d.weekday() == wd]
            self.by_weekday[wd] = self._mean(same) if len(same) >= 2 else self.flat

    @staticmethod
    def _mean(rows):
        total = {}
        for row in rows:
            for ing, a in row.items():
                total[ing] = total.get(ing, 0) + a
        return {ing: a / len(rows) for ing, a in total.items()} if rows else {}

    def on(self, ing, d):
        return self.by_weekday[d.weekday()].get(ing, 0)

    def between(self, ing, start, end):
        """Спрос с start по end, не включая end."""
        return sum(self.on(ing, start + timedelta(days=k)) for k in range((end - start).days))

    def per_day(self, ing):
        return self.flat.get(ing, 0)


def forecast(conn, today=None):
    today = day(today or date.today())
    return Forecast(history(conn, today - timedelta(days=WINDOW), today), today, _first_order_day(conn))


def _first_order_day(conn):
    first = conn.execute("SELECT MIN(created_at) FROM orders").fetchone()[0]
    return day(first) if first else None


# ---------- график поставок ----------

def next_delivery(sup, after):
    """Первый день доставки строго после after."""
    for k in range(1, 15):
        d = after + timedelta(days=k)
        if d.weekday() in sup["days"]:
            return d
    return None


def order_qty(info, fc, have_by_lot, today, d1, d2):
    """Сколько заказать к доставке d1, чтобы хватило до d2.

    have_by_lot — [(годен до | None, количество)] сейчас на складе.
    """
    ing = info["id"]
    before = fc.between(ing, today + timedelta(days=1), d1)  # уйдёт до приезда поставки
    have = sum(q for _, q in have_by_lot)
    spoil = sum(q for until, q in have_by_lot if until and until < d1)  # испортится до приезда
    left = max(have - before - max(spoil - before, 0), 0)
    cover = fc.between(ing, d1, d2)
    if cover <= 1e-9:
        return 0
    safety = max(cover * SAFETY_SHARE, fc.per_day(ing) * MIN_SAFETY_DAYS)
    need = cover + safety - left
    if info["shelf"]:  # скоропорт: не больше, чем продадим до конца срока
        need = min(need, fc.between(ing, d1, d1 + timedelta(days=info["shelf"])) - left)
    if need <= 1e-9:
        return 0
    qty = round_pack(need, info["pack"])
    if info["shelf"] and qty - need > info["pack"] / 2 and qty > info["pack"]:
        qty -= info["pack"]  # упаковка сверху наполовину лишняя — пусть лучше подстрахует запас
    return qty


def lots(conn):
    """{ingredient_id: [(годен до | None, количество)]} — старый запас без срока идёт как None."""
    out = {}
    for ing, until, left in conn.execute(
            "SELECT ingredient_id, expires_at, qty_left FROM stock_lot WHERE qty_left > 0"):
        out.setdefault(ing, []).append((date.fromisoformat(until), left))
    for ing, have in conn.execute("SELECT ingredient_id, stock FROM ingredient"):
        rest = have - sum(q for _, q in out.get(ing, []))
        if rest > 1e-9:
            out.setdefault(ing, []).append((None, rest))
    return out


def plan(conn, today=None):
    """По каждому ингредиенту: прогноз, на сколько хватит, ближайший срок, поставщик, сколько заказать."""
    today = day(today or date.today())
    fc = forecast(conn, today)
    ings, sups, have = ingredients(conn), suppliers(conn), lots(conn)
    out = {}
    for ing, info in ings.items():
        sup = sups.get(info["supplier"])
        d1 = sup and next_delivery(sup, today)
        d2 = d1 and next_delivery(sup, d1)
        per_day = fc.per_day(ing)
        qty = order_qty(info, fc, have.get(ing, []), today, d1, d2) if d1 and d2 else 0
        dated = [u for u, q in have.get(ing, []) if u]
        out[ing] = {"name": info["name"], "unit": info["unit"], "per_day": per_day,
                    "days_left": info["stock"] / per_day if per_day else None,
                    "order": qty, "delivery": d1, "supplier": sup and sup["name"],
                    "supplier_id": sup and sup["id"], "cost": value(info, qty),
                    "expires": min(dated).isoformat() if dated else None}
    return out


def deliveries(conn, today=None):
    """Ближайшая поставка от каждого поставщика: [{supplier, date, km, items, cost}]."""
    rows = plan(conn, today)
    sups = suppliers(conn)
    out = []
    for sid, sup in sorted(sups.items()):
        items = sorted((r for r in rows.values() if r["supplier_id"] == sid and r["order"]),
                       key=lambda r: r["name"])
        d1 = next_delivery(sup, day(today or date.today()))
        out.append({"supplier": sup["name"], "date": d1, "km": sup["km"], "items": items,
                    "cost": sum(r["cost"] for r in items)})
    return out
