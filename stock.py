"""Склад: остатки ингредиентов, рецепты, поставки, партии со сроком и списание.

Всё хранится в базовых единицах: мл, г, шт. 6000 мл показываем как «6 л».
"""
from datetime import date, datetime, timedelta

import i18n

SUGAR = "Сахар"
SPOON = 5  # граммов сахара в одной ложке

# название, единица, стартовый остаток, «мало» — ниже этого подсвечиваем на складе
INGREDIENTS = [
    ("Кофе в зёрнах", "г", 2000, 300),
    ("Молоко", "мл", 6000, 2000),
    ("Сливки", "мл", 2000, 500),
    ("Сахар", "г", 2000, 300),
    ("Чай чёрный", "г", 500, 50),
    ("Чай зелёный", "г", 500, 50),
    ("Матча", "г", 200, 30),
    ("Какао-порошок", "г", 1000, 150),
    ("Стаканчик", "шт", 200, 30),
    ("Сироп ваниль", "мл", 0, 150),  # пока нет в наличии
    ("Сироп карамель", "мл", 1000, 150),
    ("Сироп лесной орех", "мл", 1000, 150),
    ("Сироп кокос", "мл", 1000, 150),
    ("Корица", "г", 200, 20),
    ("Шоколадная крошка", "г", 500, 50),
    ("Кокосовая стружка", "г", 500, 50),
    ("Круассан", "шт", 20, 5),
    ("Маффин", "шт", 20, 5),
    ("Чизкейк", "шт", 10, 3),
    ("Сэндвич", "шт", 10, 3),
]

CUP = ("Стаканчик", 1)
RECIPES = {
    "ESP030": [("Кофе в зёрнах", 9), CUP],
    "AME200": [("Кофе в зёрнах", 9), CUP],
    "LAT250": [("Кофе в зёрнах", 9), ("Молоко", 200), CUP],
    "CAP300": [("Кофе в зёрнах", 18), ("Молоко", 240), CUP],
    "FLT200": [("Кофе в зёрнах", 18), ("Молоко", 150), CUP],
    "RAF300": [("Кофе в зёрнах", 9), ("Сливки", 200), ("Сахар", 10), CUP],
    "MOC300": [("Кофе в зёрнах", 9), ("Молоко", 220), ("Какао-порошок", 15), CUP],
    "TEA400": [("Чай чёрный", 5), CUP],
    "GRT400": [("Чай зелёный", 5), CUP],
    "MAT300": [("Матча", 4), ("Молоко", 250), CUP],
    "COC300": [("Какао-порошок", 25), ("Молоко", 280), CUP],
    "CRS001": [("Круассан", 1)],
    "MFN001": [("Маффин", 1)],
    "CHC001": [("Чизкейк", 1)],
    "SND001": [("Сэндвич", 1)],
}
ADDON_RECIPES = {  # по названию добавки из таблицы addon
    "Ваниль": [("Сироп ваниль", 20)],
    "Карамель": [("Сироп карамель", 20)],
    "Лесной орех": [("Сироп лесной орех", 20)],
    "Кокос": [("Сироп кокос", 20)],
    "Корица": [("Корица", 2)],
    "Какао": [("Какао-порошок", 3)],
    "Шоколадная крошка": [("Шоколадная крошка", 5)],
    "Кокосовая стружка": [("Кокосовая стружка", 5)],
}
UNITS = ("мл", "г", "шт")

MILK = "Молоко"  # обычное — оно в рецептах; альтернативное подставляется вместо него
# (название в меню, ингредиент на складе, доплата ₸)
ALT_MILKS = [
    ("Овсяное", "Молоко овсяное", 300),
    ("Миндальное", "Молоко миндальное", 350),
    ("Безлактозное", "Молоко безлактозное", 200),
]

# сколько дней хранится после поставки, если срок на упаковке не прочитали
SHELF_DAYS = {"Молоко": 7, "Сливки": 10, "Круассан": 2, "Маффин": 3, "Чизкейк": 4, "Сэндвич": 2}


def now():
    return datetime.now().isoformat(sep=" ", timespec="seconds")


def migrate_stock(conn):
    conn.execute(
        "CREATE TABLE IF NOT EXISTS ingredient ("
        " ingredient_id INTEGER PRIMARY KEY,"
        " name          TEXT NOT NULL UNIQUE,"
        " unit          TEXT NOT NULL CHECK (unit IN ('мл', 'г', 'шт')),"
        " stock         REAL NOT NULL DEFAULT 0 CHECK (stock >= 0),"
        " low_level     REAL NOT NULL DEFAULT 0)")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS recipe ("
        " product_code  TEXT    NOT NULL REFERENCES product(product_code),"
        " ingredient_id INTEGER NOT NULL REFERENCES ingredient(ingredient_id),"
        " amount        REAL    NOT NULL CHECK (amount > 0),"
        " PRIMARY KEY (product_code, ingredient_id))")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS addon_recipe ("
        " addon_id      INTEGER NOT NULL REFERENCES addon(addon_id),"
        " ingredient_id INTEGER NOT NULL REFERENCES ingredient(ingredient_id),"
        " amount        REAL    NOT NULL CHECK (amount > 0),"
        " PRIMARY KEY (addon_id, ingredient_id))")
    # журнал движения: + поставка, − списание по заказу
    conn.execute(
        "CREATE TABLE IF NOT EXISTS stock_move ("
        " move_id       INTEGER PRIMARY KEY,"
        " ingredient_id INTEGER NOT NULL REFERENCES ingredient(ingredient_id),"
        " amount        REAL    NOT NULL,"
        " created_at    TEXT    NOT NULL,"
        " order_id      INTEGER REFERENCES orders(order_id),"
        " note          TEXT)")
    _migrate_auto(conn)
    if not conn.execute("SELECT 1 FROM ingredient").fetchone():
        _seed(conn)
    _seed_milks(conn)
    _migrate_logistics(conn)


def _seed(conn):
    """Первый запуск: стартовые остатки и рецепты."""
    conn.executemany("INSERT INTO ingredient (name, unit, stock, low_level) VALUES (?, ?, ?, ?)",
                     INGREDIENTS)
    conn.executemany("UPDATE ingredient SET shelf_days = ? WHERE name = ?",
                     [(d, n) for n, d in SHELF_DAYS.items()])
    ids = dict(conn.execute("SELECT name, ingredient_id FROM ingredient"))
    products = {r[0] for r in conn.execute("SELECT product_code FROM product")}
    conn.executemany("INSERT INTO recipe VALUES (?, ?, ?)",
                     [(code, ids[n], a) for code, rows in RECIPES.items() if code in products
                      for n, a in rows])
    addons = dict(conn.execute("SELECT name, addon_id FROM addon"))
    conn.executemany("INSERT INTO addon_recipe VALUES (?, ?, ?)",
                     [(addons[name], ids[n], a) for name, rows in ADDON_RECIPES.items()
                      if name in addons for n, a in rows])
    stamp = now()
    conn.executemany("INSERT INTO stock_move (ingredient_id, amount, created_at, note) "
                     "VALUES (?, ?, ?, 'начальный остаток')",
                     [(ids[n], s, stamp) for n, _, s, _ in INGREDIENTS])


def _seed_milks(conn):
    """Альтернативное молоко: ингредиенты на складе и выбор в меню."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS milk_option ("
        " milk_id       INTEGER PRIMARY KEY,"
        " name          TEXT NOT NULL UNIQUE,"
        " price         REAL NOT NULL,"  # доплата к напитку
        " ingredient_id INTEGER NOT NULL REFERENCES ingredient(ingredient_id))")
    for title, ing_name, price in ALT_MILKS:
        conn.execute("INSERT OR IGNORE INTO ingredient (name, unit, stock, low_level, shelf_days) "
                     "VALUES (?, 'мл', 0, 1000, 30)", (ing_name,))
        ing = conn.execute("SELECT ingredient_id FROM ingredient WHERE name = ?", (ing_name,)).fetchone()[0]
        conn.execute("INSERT OR IGNORE INTO milk_option (name, price, ingredient_id) VALUES (?, ?, ?)",
                     (title, price, ing))


def _migrate_auto(conn):
    """Автосклад: сроки годности, партии, фото-сканы."""
    cols = [r[1] for r in conn.execute("PRAGMA table_info(ingredient)")]
    if "shelf_days" not in cols:
        conn.execute("ALTER TABLE ingredient ADD COLUMN shelf_days INTEGER")
        conn.executemany("UPDATE ingredient SET shelf_days = ? WHERE name = ?",
                         [(d, n) for n, d in SHELF_DAYS.items()])
    # фото поставки или пересчёта и что по нему сделали
    conn.execute(
        "CREATE TABLE IF NOT EXISTS scan ("
        " scan_id    INTEGER PRIMARY KEY,"
        " created_at TEXT NOT NULL,"
        " mode       TEXT NOT NULL CHECK (mode IN ('supply', 'count')),"
        " source     TEXT NOT NULL,"  # телеграм или api
        " image      TEXT,"
        " provider   TEXT,"
        " status     TEXT NOT NULL,"  # draft, applied, undone, error
        " result     TEXT)")          # JSON: что увидели, что приняли, что пропустили
    cols = [r[1] for r in conn.execute("PRAGMA table_info(stock_move)")]
    if "scan_id" not in cols:
        conn.execute("ALTER TABLE stock_move ADD COLUMN scan_id INTEGER REFERENCES scan(scan_id)")
    # черновик по фото: что модель увидела; склад меняется только после «Подтвердить»
    conn.execute("DROP TABLE IF EXISTS scan_question")  # прежняя схема с вопросами по одному
    conn.execute(
        "CREATE TABLE IF NOT EXISTS scan_line ("
        " line_id       INTEGER PRIMARY KEY,"
        " scan_id       INTEGER NOT NULL REFERENCES scan(scan_id),"
        " ingredient_id INTEGER REFERENCES ingredient(ingredient_id),"  # NULL — модель не поняла, что это
        " qty           REAL NOT NULL,"
        " sure          INTEGER NOT NULL,"  # 0 — количество на глаз, покажем «≈»
        " expires       TEXT,"
        " seen          TEXT)")
    # приёмка: накладная и фото товара сверяются в одном скане (receiving.py)
    cols = [r[1] for r in conn.execute("PRAGMA table_info(scan_line)")]
    if "expected" not in cols:
        conn.execute("ALTER TABLE scan_line ADD COLUMN expected REAL")  # по накладной; NULL — в ней нет
        conn.execute("ALTER TABLE scan_line ADD COLUMN photo INTEGER NOT NULL DEFAULT 1")  # 0 — на фото не видели
        conn.execute("ALTER TABLE scan_line ADD COLUMN resolved INTEGER NOT NULL DEFAULT 0")  # сотрудник ответил
    if "seen_en" not in cols:
        conn.execute("ALTER TABLE scan_line ADD COLUMN seen_en TEXT")  # что увидела модель — по-английски
    # партия с конечным сроком годности; остаток без партий — старый запас без срока
    conn.execute(
        "CREATE TABLE IF NOT EXISTS stock_lot ("
        " lot_id        INTEGER PRIMARY KEY,"
        " ingredient_id INTEGER NOT NULL REFERENCES ingredient(ingredient_id),"
        " qty_left      REAL    NOT NULL CHECK (qty_left >= 0),"
        " expires_at    TEXT    NOT NULL,"
        " created_at    TEXT    NOT NULL,"
        " scan_id       INTEGER REFERENCES scan(scan_id))")


# поставщик, км от кофейни в одну сторону, дни доставки (0 — понедельник)
SUPPLIERS = [
    ("Молочная ферма", 24, "0,2,4"),
    ("Пекарня", 7, "0,1,2,3,4,5"),
    ("Кофе и бакалея", 16, "0"),
]
DAIRY = ("Молоко", "Сливки")
BAKERY = ("Круассан", "Маффин", "Чизкейк", "Сэндвич")
# закупочная цена, ₸ за л / кг / шт
PRICES = {
    "Кофе в зёрнах": 12000, "Молоко": 650, "Сливки": 2800, "Сахар": 450, "Чай чёрный": 6000,
    "Чай зелёный": 7000, "Матча": 40000, "Какао-порошок": 5000, "Стаканчик": 45,
    "Сироп ваниль": 4500, "Сироп карамель": 4500, "Сироп лесной орех": 4500, "Сироп кокос": 4500,
    "Корица": 8000, "Шоколадная крошка": 6000, "Кокосовая стружка": 4000,
    "Круассан": 350, "Маффин": 300, "Чизкейк": 650, "Сэндвич": 750,
    "Молоко овсяное": 1900, "Молоко миндальное": 2300, "Молоко безлактозное": 900,
}
# упаковка у поставщика, в мл / г / шт
PACKS = {"Чай чёрный": 100, "Чай зелёный": 100, "Матча": 100, "Корица": 100, "Стаканчик": 50,
         "Кофе в зёрнах": 1000, "Сахар": 1000}
UNIT_PACK = {"мл": 1000, "г": 500, "шт": 1}


def _migrate_logistics(conn):
    """Поставщики с графиком доставки, закупочные цены и упаковки."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS supplier ("
        " supplier_id INTEGER PRIMARY KEY,"
        " name        TEXT NOT NULL UNIQUE,"
        " km          REAL NOT NULL,"   # от кофейни в одну сторону
        " days        TEXT NOT NULL)")  # дни доставки через запятую, 0 — понедельник
    cols = [r[1] for r in conn.execute("PRAGMA table_info(ingredient)")]
    if "supplier_id" in cols:
        return
    conn.execute("ALTER TABLE ingredient ADD COLUMN supplier_id INTEGER REFERENCES supplier(supplier_id)")
    conn.execute("ALTER TABLE ingredient ADD COLUMN price REAL NOT NULL DEFAULT 0")  # ₸ за л / кг / шт
    conn.execute("ALTER TABLE ingredient ADD COLUMN pack REAL")  # упаковка в мл / г / шт
    conn.executemany("INSERT OR IGNORE INTO supplier (name, km, days) VALUES (?, ?, ?)", SUPPLIERS)
    ids = dict(conn.execute("SELECT name, supplier_id FROM supplier"))
    for ing, name, unit in conn.execute("SELECT ingredient_id, name, unit FROM ingredient").fetchall():
        who = ("Молочная ферма" if name.startswith(DAIRY) else
               "Пекарня" if name in BAKERY else "Кофе и бакалея")
        conn.execute("UPDATE ingredient SET supplier_id = ?, price = ?, pack = ? WHERE ingredient_id = ?",
                     (ids[who], PRICES.get(name, 0), PACKS.get(name, UNIT_PACK[unit]), ing))


def _recipes(conn):
    products, addons = {}, {}
    for code, ing, amount in conn.execute("SELECT product_code, ingredient_id, amount FROM recipe"):
        products.setdefault(code, []).append((ing, amount))
    for addon, ing, amount in conn.execute("SELECT addon_id, ingredient_id, amount FROM addon_recipe"):
        addons.setdefault(addon, []).append((ing, amount))
    return products, addons


def _sugar_id(conn):
    row = conn.execute("SELECT ingredient_id FROM ingredient WHERE name = ?", (SUGAR,)).fetchone()
    return row and row[0]


def need(conn, items):
    """Сколько чего уйдёт на позиции. items: [{code, qty, sugar, syrup, topping}] → {ingredient_id: amount}."""
    products, addons = _recipes(conn)
    sugar_id = _sugar_id(conn)
    milk_id, alt = _milks(conn)
    total = {}

    def add(rows, qty):
        for ing, amount in rows:
            total[ing] = total.get(ing, 0) + amount * qty

    for it in items:
        qty = it["qty"]
        add(swap_milk(products.get(it["code"], []), milk_id, alt.get(it.get("milk"))), qty)
        for addon in (it.get("syrup"), it.get("topping")):
            if addon:
                add(addons.get(addon, []), qty)
        if it.get("sugar") and sugar_id:
            add([(sugar_id, it["sugar"] * SPOON)], qty)
    return total


def _milks(conn):
    """(id обычного молока, {milk_id: ingredient_id альтернативного})."""
    row = conn.execute("SELECT ingredient_id FROM ingredient WHERE name = ?", (MILK,)).fetchone()
    return row and row[0], dict(conn.execute("SELECT milk_id, ingredient_id FROM milk_option"))


def swap_milk(rows, milk_id, alt_id):
    """Рецепт, где обычное молоко заменено выбранным."""
    if not alt_id or not milk_id:
        return rows
    return [(alt_id if ing == milk_id else ing, amount) for ing, amount in rows]


def milk_drinks(conn):
    """Коды напитков, где есть молоко — у них можно выбрать альтернативное."""
    milk_id, _ = _milks(conn)
    return {code for code, in conn.execute("SELECT product_code FROM recipe WHERE ingredient_id = ?",
                                            (milk_id,))}


def stock(conn):
    return dict(conn.execute("SELECT ingredient_id, stock FROM ingredient"))


def shortages(conn, required):
    """Чего не хватает: [(название, нужно, есть, единица)]."""
    out = []
    for ing, name, unit, have in conn.execute("SELECT ingredient_id, name, unit, stock FROM ingredient"):
        if required.get(ing, 0) > have + 1e-9:
            out.append((name, required[ing], have, unit))
    return out


def availability(conn, reserved=None):
    """Что ещё можно взять, учитывая уже лежащее в корзине (reserved).

    → (коды доступных товаров, id доступных добавок, максимум ложек сахара,
       доступное молоко: 0 — обычное, иначе milk_id)
    """
    left = stock(conn)
    for ing, amount in (reserved or {}).items():
        left[ing] = left.get(ing, 0) - amount
    fits = lambda rows: all(left.get(ing, 0) + 1e-9 >= amount for ing, amount in rows)
    products, addons = _recipes(conn)
    milk_id, alt = _milks(conn)
    # напиток доступен, если хватает хоть на одно молоко
    fits_any = lambda rows: fits(rows) or any(fits(swap_milk(rows, milk_id, a)) for a in alt.values())
    codes = {r[0] for r in conn.execute("SELECT product_code FROM product")
             if fits_any(products.get(r[0], []))}
    addon_ids = {r[0] for r in conn.execute("SELECT addon_id FROM addon")
                 if fits(addons.get(r[0], []))}
    sugar_id = _sugar_id(conn)
    max_sugar = 3 if not sugar_id else int(min(3, max(left.get(sugar_id, 0), 0) // SPOON))
    portion = max((a for rows in products.values() for ing, a in rows if ing == milk_id), default=0)
    milks = {m for m, ing in [(0, milk_id), *alt.items()] if left.get(ing, 0) + 1e-9 >= portion}
    return codes, addon_ids, max_sugar, milks


def take(conn, required, order_id, note="заказ"):
    """Списывает ингредиенты по заказу. Вызывать внутри той же транзакции, что и заказ."""
    stamp = now()
    for ing, amount in required.items():
        use_lots(conn, ing, amount)
        conn.execute("UPDATE ingredient SET stock = stock - ? WHERE ingredient_id = ?", (amount, ing))
        conn.execute("INSERT INTO stock_move (ingredient_id, amount, created_at, order_id, note) "
                     "VALUES (?, ?, ?, ?, ?)", (ing, -amount, stamp, order_id, note))


def use_lots(conn, ing, qty):
    """Расход по FIFO: сначала старый запас без срока, потом партии с самым близким сроком.

    Вызывать ДО того, как уменьшили ingredient.stock.
    """
    have = conn.execute("SELECT stock FROM ingredient WHERE ingredient_id = ?", (ing,)).fetchone()[0]
    lots = conn.execute("SELECT lot_id, qty_left FROM stock_lot WHERE ingredient_id = ? AND qty_left > 0 "
                        "ORDER BY expires_at, lot_id", (ing,)).fetchall()
    qty -= max(have - sum(q for _, q in lots), 0)  # запас без срока
    for lot_id, left in lots:
        if qty <= 1e-9:
            break
        used = min(left, qty)
        conn.execute("UPDATE stock_lot SET qty_left = qty_left - ? WHERE lot_id = ?", (used, lot_id))
        qty -= used


def supply(conn, ingredient_id, amount, note="", expires=None, scan_id=None, lot=True):
    """Приход (amount > 0) или списание (amount < 0). Приход с известным сроком — новая партия.

    lot=False — излишек при пересчёте или отмена: это не новая поставка, срок не заводим.
    """
    if amount < 0:
        use_lots(conn, ingredient_id, -amount)
    conn.execute("UPDATE ingredient SET stock = stock + ? WHERE ingredient_id = ?", (amount, ingredient_id))
    stamp = now()
    conn.execute("INSERT INTO stock_move (ingredient_id, amount, created_at, note, scan_id) "
                 "VALUES (?, ?, ?, ?, ?)",
                 (ingredient_id, amount, stamp, note or "поставка", scan_id))
    if amount > 0 and lot:
        if not expires:
            days = conn.execute("SELECT shelf_days FROM ingredient WHERE ingredient_id = ?",
                                (ingredient_id,)).fetchone()[0]
            expires = days and (date.today() + timedelta(days=days)).isoformat()
        if expires:
            conn.execute("INSERT INTO stock_lot (ingredient_id, qty_left, expires_at, created_at, scan_id) "
                         "VALUES (?, ?, ?, ?, ?)", (ingredient_id, amount, expires, stamp, scan_id))


def expire(conn, today=None):
    """Автосписание просрочки: всё из партий, чей срок прошёл. → [(название, сколько, единица)]."""
    today = today or date.today().isoformat()
    done = []
    for lot_id, ing, left, until, name, unit, have in conn.execute(
            "SELECT l.lot_id, l.ingredient_id, l.qty_left, l.expires_at, g.name, g.unit, g.stock "
            "FROM stock_lot l JOIN ingredient g ON g.ingredient_id = l.ingredient_id "
            "WHERE l.qty_left > 0 AND l.expires_at < ?", (today,)).fetchall():
        left = min(left, have)
        conn.execute("UPDATE stock_lot SET qty_left = 0 WHERE lot_id = ?", (lot_id,))
        if left > 1e-9:
            conn.execute("UPDATE ingredient SET stock = stock - ? WHERE ingredient_id = ?", (left, ing))
            conn.execute("INSERT INTO stock_move (ingredient_id, amount, created_at, note) "
                         "VALUES (?, ?, ?, ?)",
                         (ing, -left, now(), f"просрочено (годен до {until})"))
            done.append((name, left, unit))
    return done


def amount(value, unit):
    """6000 мл → «6 л», 1500 г → «1,5 кг», 12 шт → «12 шт»."""
    big = {"мл": "л", "г": "кг"}.get(unit)
    if big and abs(value) >= 1000:
        value, unit = value / 1000, big
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    if i18n.lang() == "en":
        return f"{text} {i18n.UNITS_EN[unit]}"
    return f"{text.replace('.', ',')} {unit}"
