"""Связь склада с кассой (POS).

Наша касса — сайт (app.py) — пишет заказы прямо в qwe.db и сама списывает склад.
Для любой другой кассы (Poster, iiko, …) есть вебхук продажи: касса присылает позиции,
склад списывает ингредиенты. Повторная отправка той же продажи не спишет дважды.
"""
import json

import stock


def migrate(conn):
    conn.execute(
        "CREATE TABLE IF NOT EXISTS pos_sale ("
        " external_id TEXT PRIMARY KEY,"  # номер чека во внешней кассе
        " created_at  TEXT NOT NULL,"
        " items       TEXT NOT NULL)")


def menu(conn):
    """Меню с ценами и тем, хватает ли сейчас ингредиентов."""
    codes, addon_ids, max_sugar, milk_ids = stock.availability(conn)
    products = [{"code": code, "name": name, "size_ml": size, "price": price, "available": code in codes}
                for code, name, size, price in conn.execute(
                    "SELECT product_code, name, size_ml, price FROM product ORDER BY name")]
    addons = [{"id": i, "kind": kind, "name": name, "price": price, "available": i in addon_ids}
              for i, kind, name, price in conn.execute("SELECT addon_id, kind, name, price FROM addon")]
    milks = [{"id": i, "name": name, "price": price, "available": i in milk_ids}
             for i, name, price in conn.execute("SELECT milk_id, name, price FROM milk_option")]
    return {"products": products, "addons": addons, "milks": milks, "max_sugar": max_sugar,
            "regular_milk_available": 0 in milk_ids}


def orders_after(conn, after_id=0, limit=50):
    """Лента заказов нашей кассы — для бота, аналитики и внешних систем."""
    rows = conn.execute(
        "SELECT o.order_id, o.created_at, COALESCE(c.name, ''), COALESCE(b.name, '') FROM orders o "
        "LEFT JOIN customer c ON c.customer_id = o.customer_id "
        "LEFT JOIN barista b ON b.barista_id = o.barista_id "
        "WHERE o.order_id > ? ORDER BY o.order_id LIMIT ?", (after_id, limit)).fetchall()
    out = []
    for order_id, at, customer, barista in rows:
        items = [{"code": code, "name": name, "qty": qty, "price": price}
                 for code, name, qty, price in conn.execute(
                     "SELECT i.product_code, p.name, i.qty, i.unit_price FROM order_item i "
                     "JOIN product p ON p.product_code = i.product_code WHERE i.order_id = ?", (order_id,))]
        out.append({"id": order_id, "created_at": at, "customer": customer, "barista": barista,
                    "items": items, "total": sum(i["qty"] * i["price"] for i in items)})
    return out


def record_sale(conn, external_id, items):
    """Продажа из внешней кассы. items: [{code, qty, sugar?, syrup?, topping?, milk?}] (id добавок и альтернативного молока).

    → ("ok" | "duplicate" | "short", список нехватки)
    """
    conn.execute("BEGIN IMMEDIATE")
    if conn.execute("SELECT 1 FROM pos_sale WHERE external_id = ?", (external_id,)).fetchone():
        return "duplicate", []
    required = stock.need(conn, items)
    missing = [{"ingredient": n, "need": need, "have": have, "unit": u}
               for n, need, have, u in stock.shortages(conn, required)]
    # продажа уже случилась на кассе — списываем что есть, нехватку показываем
    have = stock.stock(conn)
    stock.take(conn, {i: min(a, have.get(i, 0)) for i, a in required.items()}, None,
               f"продажа POS №{external_id}")
    conn.execute("INSERT INTO pos_sale VALUES (?, ?, ?)",
                 (external_id, stock.now(), json.dumps(items, ensure_ascii=False)))
    return ("short" if missing else "ok"), missing
