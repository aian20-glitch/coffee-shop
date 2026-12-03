"""Общее для сайтов (app.py, admin.py), API (api.py) и бота (bot.py): база, деньги, телефоны."""
import os
import socket
import sqlite3

import pos
from i18n import _, tr
from stock import migrate_stock

SUGAR = ["Без сахара", "1 ложка", "2 ложки", "3 ложки"]
REPORT_SIZE = 10  # каждые 10 заказов — отчёт бухгалтеру
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "qwe.db")

ADDONS = [
    ("syrup", "Ваниль", 250), ("syrup", "Карамель", 250),
    ("syrup", "Лесной орех", 250), ("syrup", "Кокос", 250),
    ("topping", "Корица", 100), ("topping", "Какао", 100),
    ("topping", "Шоколадная крошка", 150), ("topping", "Кокосовая стружка", 150),
]


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def money(value):
    return f"{value:,.0f} ₸".replace(",", " ")


def cache_static(app):
    """Статика с ?v=<время правки файла> кэшируется браузером на год: страницы не перезапрашивают
    фото и стили при каждом переходе. Файл поменяли — сменилось v, браузер скачает новый."""
    from flask import request

    @app.url_defaults
    def static_version(endpoint, values):
        if endpoint == "static" and "filename" in values and "v" not in values:
            try:
                values["v"] = int(os.stat(os.path.join(app.static_folder, values["filename"])).st_mtime)
            except OSError:
                pass  # файла нет (например, фото товара) — без версии, как раньше

    @app.after_request
    def long_cache(resp):
        if request.endpoint == "static" and request.args.get("v") and resp.status_code in (200, 304):
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return resp


def lan_ip():
    """IP компьютера в Wi-Fi сети — по нему телефон откроет ссылку из QR."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # пакеты не отправляются, только выбор интерфейса
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def digits(phone):
    """Только цифры телефона; 8XXXXXXXXXX приводим к 7XXXXXXXXXX."""
    d = "".join(ch for ch in phone if ch.isdigit())
    if len(d) == 11 and d.startswith("8"):
        d = "7" + d[1:]
    return d


def find_customer_by_phone(conn, phone):
    """(customer_id, name) по телефону или None."""
    target = digits(phone)
    for cid, stored in conn.execute("SELECT customer_id, phone FROM customer_phone"):
        if digits(stored) == target:
            return conn.execute(
                "SELECT customer_id, name FROM customer WHERE customer_id = ?",
                (cid,)).fetchone()
    return None


def options_text(sugar, syrup, topping, milk=None):
    """«овсяное молоко · сахар 2 ложки · сироп «Карамель» · корица» — только то, что выбрано."""
    parts = []
    if milk:
        parts.append(_("{m} молоко", m=tr(milk).lower()))
    if sugar:
        parts.append(_("сахар {s}", s=tr(SUGAR[sugar])))
    if syrup:
        parts.append(_("сироп «{s}»", s=tr(syrup)))
    if topping:
        parts.append(tr(topping).lower())
    return " · ".join(parts)


def migrate():
    """Доводит схему qwe.db до нужной сайтам. Повторный запуск ничего не ломает."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")  # оба сайта стартуют одновременно — по очереди
        conn.execute(
            "CREATE TABLE IF NOT EXISTS addon ("
            " addon_id INTEGER PRIMARY KEY,"
            " kind     TEXT NOT NULL CHECK (kind IN ('syrup', 'topping')),"
            " name     TEXT NOT NULL,"
            " price    REAL NOT NULL)")
        if not conn.execute("SELECT 1 FROM addon").fetchone():
            conn.executemany("INSERT INTO addon (kind, name, price) VALUES (?, ?, ?)", ADDONS)
        migrate_stock(conn)  # склад: ингредиенты, рецепты, журнал движения
        pos.migrate(conn)  # продажи из внешних касс

        cols = [r[1] for r in conn.execute("PRAGMA table_info(order_item)")]
        if "item_id" not in cols:
            # старый ключ (order_id, product_code) не пускает два латте с разным сиропом в один заказ
            conn.execute(
                "CREATE TABLE order_item_new ("
                " item_id      INTEGER PRIMARY KEY,"
                " order_id     INTEGER NOT NULL REFERENCES orders(order_id),"
                " product_code TEXT    NOT NULL REFERENCES product(product_code),"
                " qty          INTEGER NOT NULL,"
                " unit_price   REAL    NOT NULL,"  # цена за штуку вместе с добавками
                " sugar        INTEGER NOT NULL DEFAULT 0 CHECK (sugar BETWEEN 0 AND 3),"
                " syrup_id     INTEGER REFERENCES addon(addon_id),"
                " topping_id   INTEGER REFERENCES addon(addon_id))")
            conn.execute(
                "INSERT INTO order_item_new (order_id, product_code, qty, unit_price) "
                "SELECT order_id, product_code, qty, unit_price FROM order_item "
                "ORDER BY order_id, product_code")
            conn.execute("DROP TABLE order_item")
            conn.execute("ALTER TABLE order_item_new RENAME TO order_item")

        conn.execute(
            "CREATE TABLE IF NOT EXISTS report ("
            " report_id    INTEGER PRIMARY KEY,"
            " created_at   TEXT NOT NULL,"
            " orders_count INTEGER NOT NULL,"
            " revenue      REAL NOT NULL)")
        cols = [r[1] for r in conn.execute("PRAGMA table_info(order_item)")]
        if "milk_id" not in cols:  # альтернативное молоко вместо обычного
            conn.execute("ALTER TABLE order_item ADD COLUMN milk_id INTEGER REFERENCES milk_option(milk_id)")
        cols = [r[1] for r in conn.execute("PRAGMA table_info(orders)")]
        if "report_id" not in cols:
            conn.execute("ALTER TABLE orders ADD COLUMN report_id INTEGER REFERENCES report(report_id)")

        # устройство, которое мы «запомнили» — с него вход без пароля
        conn.execute(
            "CREATE TABLE IF NOT EXISTS device ("
            " token       TEXT PRIMARY KEY,"
            " customer_id INTEGER NOT NULL REFERENCES customer(customer_id),"
            " created_at  TEXT NOT NULL)")
        # QR на экране корзины; customer_id заполняется, когда телефон подтвердил вход
        conn.execute(
            "CREATE TABLE IF NOT EXISTS login_qr ("
            " token       TEXT PRIMARY KEY,"
            " created_at  TEXT NOT NULL,"
            " customer_id INTEGER REFERENCES customer(customer_id))")
        make_reports(conn)


def make_reports(conn):
    """Каждые REPORT_SIZE заказов без отчёта собирает в отчёт для бухгалтерии."""
    while True:
        ids = [r[0] for r in conn.execute(
            "SELECT order_id FROM orders WHERE report_id IS NULL "
            "ORDER BY created_at, order_id LIMIT ?",
            (REPORT_SIZE,))]
        if len(ids) < REPORT_SIZE:
            return
        marks = ",".join("?" * len(ids))
        created_at, revenue = conn.execute(
            "SELECT MAX(o.created_at), COALESCE(SUM(i.qty * i.unit_price), 0) FROM orders o "
            f"LEFT JOIN order_item i ON i.order_id = o.order_id WHERE o.order_id IN ({marks})",
            ids).fetchone()
        report_id = conn.execute(
            "INSERT INTO report (created_at, orders_count, revenue) VALUES (?, ?, ?)",
            (created_at, len(ids), revenue)).lastrowid
        conn.execute(f"UPDATE orders SET report_id = ? WHERE order_id IN ({marks})",
                     [report_id, *ids])


def load_orders(conn, where="", params=(), limit=None):
    """Заказы с клиентом, баристой и составом. where — условие на orders o."""
    rows = conn.execute(
        "SELECT o.order_id, o.created_at, o.customer_id, COALESCE(c.name, '—'), "
        "       (SELECT phone FROM customer_phone WHERE customer_id = o.customer_id "
        "        ORDER BY phone_seq LIMIT 1), COALESCE(b.name, '—') "
        "FROM orders o "
        "LEFT JOIN customer c ON c.customer_id = o.customer_id "
        "LEFT JOIN barista b ON b.barista_id = o.barista_id "
        f"{where} ORDER BY o.order_id DESC" + (f" LIMIT {int(limit)}" if limit else ""),
        params).fetchall()
    orders = {r[0]: {"id": r[0], "created_at": r[1], "customer_id": r[2], "customer": r[3],
                     "phone": r[4] or "", "barista": r[5], "items": [], "total": 0}
              for r in rows}
    if not orders:
        return []
    marks = ",".join("?" * len(orders))
    for oid, name, size, qty, price, sugar, syrup, topping, milk in conn.execute(
            "SELECT i.order_id, p.name, p.size_ml, i.qty, i.unit_price, i.sugar, s.name, t.name, m.name "
            "FROM order_item i "
            "JOIN product p ON p.product_code = i.product_code "
            "LEFT JOIN addon s ON s.addon_id = i.syrup_id "
            "LEFT JOIN addon t ON t.addon_id = i.topping_id "
            "LEFT JOIN milk_option m ON m.milk_id = i.milk_id "
            f"WHERE i.order_id IN ({marks}) ORDER BY i.item_id", list(orders)):
        orders[oid]["items"].append({"name": name, "size": size, "qty": qty, "price": price,
                                     "options": options_text(sugar, syrup, topping, milk)})
        orders[oid]["total"] += qty * price
    return list(orders.values())
