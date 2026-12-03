"""Сайт для клиентов: меню → корзина → вход по QR → заказ. http://localhost:8000"""
import random
import secrets
import sqlite3
from datetime import datetime, timedelta

import qrcode
import qrcode.image.svg
from flask import (Flask, abort, flash, g, jsonify, make_response, redirect, render_template,
                   request, session, url_for)

import config
from common import (SUGAR, cache_static, connect, digits, find_customer_by_phone, lan_ip, load_orders,
                    make_reports, migrate, money, options_text)
import i18n
from i18n import _, tr
from stock import availability, milk_drinks, need, shortages, take

PORT = 8000
QR_TTL = timedelta(minutes=10)
DEVICE_COOKIE = "device"
DEVICE_AGE = 365 * 24 * 3600

app = Flask(__name__)
app.secret_key = config.ensure("CLIENT_SECRET_KEY")
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.add_template_filter(money)
i18n.install(app)
cache_static(app)


def now():
    return datetime.now().isoformat(sep=" ", timespec="seconds")


# ---------- корзина: список позиций в сессии ----------

def get_cart():
    cart = session.get("cart", [])  # [{"code", "sugar", "syrup", "topping", "milk", "qty"}]
    if not isinstance(cart, list):  # корзина из старой версии сайта — сбрасываем
        return []
    return [dict(it) for it in cart]  # копия: правки попадут в сессию только через save_cart


def save_cart(cart):
    session["cart"] = cart


def short_names(conn, items):
    """Каких ингредиентов не хватит на эти позиции — через запятую, или ''."""
    return ", ".join(tr(name).lower() for name, *rest in shortages(conn, need(conn, items)))


def cart_lines(conn, cart):
    """Позиции корзины с названиями и ценами из БД."""
    products = {r[0]: r for r in conn.execute(
        "SELECT product_code, name, price, size_ml FROM product")}
    addons = {r[0]: r for r in conn.execute("SELECT addon_id, name, price FROM addon")}
    milks = {r[0]: r for r in conn.execute("SELECT milk_id, name, price FROM milk_option")}
    lines = []
    for i, it in enumerate(cart):
        p = products.get(it["code"])
        if not p:
            continue
        syrup, topping = addons.get(it["syrup"]), addons.get(it["topping"])
        milk = milks.get(it.get("milk"))
        lines.append({
            "index": i, "code": p[0], "name": p[1], "size": p[3], "qty": it["qty"],
            "sugar": it["sugar"], "syrup": it["syrup"], "topping": it["topping"], "milk": it.get("milk"),
            "unit_price": p[2] + sum(x[2] for x in (syrup, topping, milk) if x),
            "options": options_text(it["sugar"], syrup and syrup[1], topping and topping[1], milk and milk[1]),
        })
    return lines


# ---------- кто зашёл ----------

def new_device(conn, customer_id):
    token = secrets.token_urlsafe(24)
    conn.execute("INSERT INTO device (token, customer_id, created_at) VALUES (?, ?, ?)",
                 (token, customer_id, now()))
    return token


def device_customer(conn):
    """(customer_id, name, phone) по cookie запомненного устройства или None."""
    token = request.cookies.get(DEVICE_COOKIE)
    if not token:
        return None
    return conn.execute(
        "SELECT c.customer_id, c.name, "
        "       (SELECT phone FROM customer_phone WHERE customer_id = c.customer_id "
        "        ORDER BY phone_seq LIMIT 1) "
        "FROM device d JOIN customer c ON c.customer_id = d.customer_id "
        "WHERE d.token = ?", (token,)).fetchone()


@app.before_request
def resolve_customer():
    if request.endpoint == "static" or "customer" in session:
        return
    with connect() as conn:
        token = session.get("qr_token")
        if token:  # телефон подтвердил вход по QR этой корзины
            row = conn.execute(
                "SELECT c.customer_id, c.name FROM login_qr q "
                "JOIN customer c ON c.customer_id = q.customer_id WHERE q.token = ?",
                (token,)).fetchone()
            if row:
                conn.execute("DELETE FROM login_qr WHERE token = ?", (token,))
                session.pop("qr_token")
                session["customer"] = {"id": row[0], "name": row[1]}
                g.device = new_device(conn, row[0])  # в следующий раз — сразу внутри
                return
        me = device_customer(conn)
        if me:
            session["customer"] = {"id": me[0], "name": me[1]}


@app.after_request
def remember_device(resp):
    if g.get("device"):
        resp.set_cookie(DEVICE_COOKIE, g.device, max_age=DEVICE_AGE, httponly=True, samesite="Lax")
    return resp


@app.context_processor
def inject_globals():
    return {"cart_count": sum(it["qty"] for it in get_cart()),
            "customer": session.get("customer"), "site": "client"}


# ---------- меню ----------

@app.route("/")
def menu():
    with connect() as conn:
        products = conn.execute(
            "SELECT product_code, name, price, size_ml FROM product ORDER BY name").fetchall()
        addons = conn.execute("SELECT addon_id, kind, name, price FROM addon ORDER BY addon_id").fetchall()
        # что ещё есть на складе, если вычесть уже лежащее в корзине
        in_stock, addons_ok, max_sugar, milks_ok = availability(conn, need(conn, get_cart()))
        milks = conn.execute("SELECT milk_id, name, price FROM milk_option ORDER BY price").fetchall()
        with_milk = milk_drinks(conn)
    # чего нет на складе — просто не показываем
    products = [p for p in products if p[0] in in_stock]
    addons = [a for a in addons if a[0] in addons_ok]
    return render_template(
        "menu.html", drinks=[p for p in products if p[3]], food=[p for p in products if not p[3]],
        syrups=[a for a in addons if a[1] == "syrup"], toppings=[a for a in addons if a[1] == "topping"],
        sugar=SUGAR[:max_sugar + 1], with_milk=with_milk, regular_milk=0 in milks_ok,
        milks=[m for m in milks if m[0] in milks_ok])


@app.post("/add/<code>")
def add(code):
    with connect() as conn:
        product = conn.execute("SELECT size_ml FROM product WHERE product_code = ?", (code,)).fetchone()
        if not product:
            abort(404)
        sugar, syrup, topping, milk = 0, None, None, None
        if product[0]:  # напиток — берём добавки из окна выбора
            sugar = min(max(request.form.get("sugar", 0, type=int), 0), 3)
            kinds = dict(conn.execute("SELECT addon_id, kind FROM addon"))
            syrup = request.form.get("syrup", type=int)
            topping = request.form.get("topping", type=int)
            syrup = syrup if kinds.get(syrup) == "syrup" else None
            topping = topping if kinds.get(topping) == "topping" else None
            if code in milk_drinks(conn):  # 0 или пусто — обычное молоко
                milk = request.form.get("milk", type=int)
                known = {r[0] for r in conn.execute("SELECT milk_id FROM milk_option")}
                milk = milk if milk in known else None
        cart = get_cart()
        for it in cart:
            if (it["code"], it["sugar"], it["syrup"], it["topping"], it.get("milk")) == \
                    (code, sugar, syrup, topping, milk):
                it["qty"] += 1
                break
        else:
            cart.append({"code": code, "sugar": sugar, "syrup": syrup, "topping": topping, "milk": milk,
                         "qty": 1})
        missing = short_names(conn, cart)
    if missing:
        flash(_("Не хватает на складе: {missing}. Выберите что-нибудь другое.", missing=missing))
        return redirect(url_for("menu") + f"#{code}")
    save_cart(cart)
    return redirect(url_for("menu") + f"#{code}")


# ---------- корзина и вход по QR ----------

@app.post("/cart/change")
def change():
    cart = get_cart()
    i = request.form.get("index", -1, type=int)
    if 0 <= i < len(cart):
        plus = request.form.get("op") == "plus"
        cart[i]["qty"] += 1 if plus else -1
        if cart[i]["qty"] <= 0:
            cart.pop(i)
        if plus:
            with connect() as conn:
                missing = short_names(conn, cart)
            if missing:
                flash(_("Больше нет: не хватает на складе — {missing}.", missing=missing))
                return redirect(url_for("cart"))
    save_cart(cart)
    return redirect(url_for("cart"))


def qr_alive(conn, token):
    """QR этой корзины ещё не истёк (живёт QR_TTL)."""
    fresh = (datetime.now() - QR_TTL).isoformat(sep=" ", timespec="seconds")
    return bool(token and conn.execute(
        "SELECT 1 FROM login_qr WHERE token = ? AND created_at > ?", (token, fresh)).fetchone())


def qr_token(conn):
    """Токен QR для этой корзины: старый, если ещё живой, иначе новый."""
    token = session.get("qr_token")
    if qr_alive(conn, token):
        return token
    fresh = (datetime.now() - QR_TTL).isoformat(sep=" ", timespec="seconds")
    conn.execute("DELETE FROM login_qr WHERE created_at <= ?", (fresh,))
    token = secrets.token_urlsafe(16)
    conn.execute("INSERT INTO login_qr (token, created_at) VALUES (?, ?)", (token, now()))
    session["qr_token"] = token
    return token


@app.route("/cart")
def cart():
    qr_svg = None
    with connect() as conn:
        lines = cart_lines(conn, get_cart())
        missing = short_names(conn, lines)  # пока клиент думал, кто-то мог купить последнее
        if lines and "customer" not in session:
            token = qr_token(conn)
            link = f"http://{lan_ip()}:{PORT}{url_for('scan', token=token)}"
            qr_svg = qrcode.make(link, image_factory=qrcode.image.svg.SvgPathImage,
                                 border=2).to_string(encoding="unicode")
    total = sum(l["unit_price"] * l["qty"] for l in lines)
    return render_template("cart.html", lines=lines, total=total, qr_svg=qr_svg,
                           token=session.get("qr_token"), missing=missing)


@app.route("/qr/status")
def qr_status():
    """Корзина спрашивает раз в 2 секунды: телефон уже подтвердил вход? QR ещё живой?
    Истёк (корзину оставили открытой на 10+ минут) — корзина перезагрузится и покажет новый."""
    if "customer" in session:
        return jsonify(ok=True, expired=False)
    with connect() as conn:
        alive = qr_alive(conn, session.get("qr_token"))
    return jsonify(ok=False, expired=not alive)


@app.route("/q/<token>", methods=["GET", "POST"])
def scan(token):
    """Страница, которая открывается на телефоне после сканирования QR."""
    device = None
    with connect() as conn:
        fresh = (datetime.now() - QR_TTL).isoformat(sep=" ", timespec="seconds")
        row = conn.execute("SELECT customer_id FROM login_qr WHERE token = ? AND created_at > ?",
                           (token, fresh)).fetchone()
        if not row:
            return render_template("scan.html", step="expired")
        if row[0]:
            return render_template("scan.html", step="done")
        me = device_customer(conn)
        form = request.form
        if request.method == "GET":
            return render_template("scan.html", step="confirm" if me else "phone", me=me)

        if form.get("action") == "forget":  # «это не я» — забываем устройство
            conn.execute("DELETE FROM device WHERE token = ?", (request.cookies.get(DEVICE_COOKIE),))
            resp = make_response(render_template("scan.html", step="phone"))
            resp.delete_cookie(DEVICE_COOKIE)
            return resp

        if form.get("action") == "confirm" and me:
            customer_id = me[0]
        else:
            phone = form.get("phone", "")
            if len(digits(phone)) != 11:
                flash(_("Введите номер полностью, например +7 701 111 22 33."))
                return render_template("scan.html", step="phone", phone=phone)
            found = find_customer_by_phone(conn, phone)
            if found:  # номер уже знаем — сразу внутри, без пароля
                customer_id = found[0]
            else:  # новый клиент — только имя
                name = form.get("name", "").strip()
                if not name:
                    return render_template("scan.html", step="name", phone=phone)
                try:
                    customer_id = conn.execute(
                        "INSERT INTO customer (name, joined_at) VALUES (?, ?)",
                        (name, datetime.now().strftime("%Y-%m-%d"))).lastrowid
                    conn.execute(
                        "INSERT INTO customer_phone (customer_id, phone_seq, phone, label) "
                        "VALUES (?, 1, ?, 'мобильный')", (customer_id, "+" + digits(phone)))
                except sqlite3.Error as e:
                    flash(_("Не удалось сохранить клиента: {e}", e=e))
                    return render_template("scan.html", step="name", phone=phone)
            device = new_device(conn, customer_id)
        conn.execute("UPDATE login_qr SET customer_id = ? WHERE token = ?", (customer_id, token))
    resp = make_response(render_template("scan.html", step="done"))
    if device:
        resp.set_cookie(DEVICE_COOKIE, device, max_age=DEVICE_AGE, httponly=True, samesite="Lax")
    return resp


@app.route("/logout")
def logout():
    with connect() as conn:
        conn.execute("DELETE FROM device WHERE token = ?", (request.cookies.get(DEVICE_COOKIE),))
    session.pop("customer", None)
    resp = redirect(url_for("menu"))
    resp.delete_cookie(DEVICE_COOKIE)
    return resp


# ---------- заказ ----------

@app.post("/checkout")
def checkout():
    customer = session.get("customer")
    if not customer or not get_cart():
        return redirect(url_for("cart"))
    try:
        with connect() as conn:  # транзакция: commit при успехе, rollback при ошибке
            conn.execute("BEGIN IMMEDIATE")  # два заказа одновременно не спишут один литр молока
            lines = cart_lines(conn, get_cart())
            required = need(conn, lines)
            missing = ", ".join(tr(n).lower() for n, *rest in shortages(conn, required))
            if missing:
                flash(_("Не хватает на складе: {missing}. Уберите позицию из корзины.", missing=missing))
                return redirect(url_for("cart"))
            barista_ids = [r[0] for r in conn.execute("SELECT barista_id FROM barista")]
            order_id = conn.execute(
                "INSERT INTO orders (customer_id, barista_id, created_at) VALUES (?, ?, ?)",
                (customer["id"], random.choice(barista_ids),
                 datetime.now().strftime("%Y-%m-%d %H:%M"))).lastrowid
            conn.executemany(
                "INSERT INTO order_item (order_id, product_code, qty, unit_price, sugar, syrup_id, topping_id, "
                "milk_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [(order_id, l["code"], l["qty"], l["unit_price"], l["sugar"], l["syrup"], l["topping"], l["milk"])
                 for l in lines])
            take(conn, required, order_id)  # списываем ингредиенты со склада
            make_reports(conn)
    except sqlite3.Error as e:
        flash(_("Не удалось сохранить заказ: {e}", e=e))
        return redirect(url_for("cart"))
    save_cart([])
    # после заказа — выход: следующий гость начинает с чистого листа
    with connect() as conn:
        conn.execute("DELETE FROM device WHERE token = ?", (request.cookies.get(DEVICE_COOKIE),))
    session.pop("customer", None)
    session["last_order"] = order_id  # чек этого заказа ещё можно открыть
    resp = redirect(url_for("order", order_id=order_id))
    resp.delete_cookie(DEVICE_COOKIE)
    return resp


@app.route("/order/<int:order_id>")
def order(order_id):
    customer = session.get("customer")
    with connect() as conn:
        found = load_orders(conn, "WHERE o.order_id = ?", (order_id,))
    own = customer and found and found[0]["customer_id"] == customer["id"]
    if not found or not (own or session.get("last_order") == order_id):
        abort(404)  # чужие заказы не показываем
    return render_template("order.html", order=found[0])


if __name__ == "__main__":
    migrate()
    print(f" * С телефона: http://{lan_ip()}:{PORT}")
    app.run(host="0.0.0.0", port=PORT, load_dotenv=False)  # .env читает config.py
