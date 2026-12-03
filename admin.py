"""Сайт персонала: кто, что и у какого баристы заказал + бухгалтерия. http://localhost:8001"""
import hmac
import secrets
import sqlite3
import time
from datetime import timedelta
from urllib.parse import urlsplit

from flask import Flask, abort, flash, make_response, redirect, render_template, request, session, url_for

import autostock
import config
import i18n
import report_pdf
from common import REPORT_SIZE, cache_static, connect, load_orders, make_reports, migrate, money
from i18n import _, tr
from stock import UNITS, amount, supply

PORT = 8001

app = Flask(__name__)
app.secret_key = config.ensure("STAFF_SECRET_KEY")
app.config.update(
    SESSION_COOKIE_NAME="staff_session",  # у localhost cookie общие для всех портов — не путаем с сайтом клиентов
    SESSION_COOKIE_SAMESITE="Strict",
    SESSION_COOKIE_HTTPONLY=True,
    PERMANENT_SESSION_LIFETIME=timedelta(hours=12),  # одна смена
)
# Пароль персонала: STAFF_PASSWORD в .env. Нет — придумаем и запишем туда же.
EASY = "abcdefghjkmnpqrstuvwxyz23456789"  # без 0/o, 1/l/i — легко набрать без ошибок
STAFF_PASSWORD = config.ensure("STAFF_PASSWORD", lambda: "".join(secrets.choice(EASY) for _ in range(10)))
OPEN = {"login", "static", "set_lang"}
MAX_TRIES, LOCK_SECONDS = 5, 60
failed = {}  # ip -> (попыток подряд, когда последняя)
app.add_template_filter(money)
app.add_template_filter(amount)
i18n.install(app)
cache_static(app)


@app.context_processor
def inject_globals():
    return {"site": "admin", "staff": session.get("staff", False)}


def same_origin():
    """Пост пришёл с нашей же страницы, а не с чужого сайта (защита от CSRF)."""
    sent = request.headers.get("Origin") or request.headers.get("Referer")
    if not sent:
        return False
    url = urlsplit(sent)
    return f"{url.scheme}://{url.netloc}" == request.host_url.rstrip("/")


@app.before_request
def require_staff():
    if request.method == "POST" and not same_origin():
        abort(403)
    if request.endpoint in OPEN or session.get("staff"):
        return None
    return redirect(url_for("login", next=request.full_path if request.query_string else request.path))


def safe_next(target):
    """Куда вернуть после входа: только путь на этом же сайте. «//evil.com», «/\\evil.com» → заказы."""
    parts = urlsplit(target)
    if ("\\" in target or any(ord(c) < 32 or ord(c) == 127 for c in target)
            or parts.scheme or parts.netloc or not target.startswith("/") or target.startswith("//")):
        return url_for("orders")
    return target


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("staff"):
        return redirect(url_for("orders"))
    ip = request.remote_addr
    tries, last = failed.get(ip, (0, 0))
    wait = int(LOCK_SECONDS - (time.time() - last)) if tries >= MAX_TRIES else 0
    if request.method == "POST":
        if wait > 0:
            flash(_("Слишком много попыток. Подождите {sec} с.", sec=wait))
        elif hmac.compare_digest(request.form.get("password", "").strip().encode(), STAFF_PASSWORD.encode()):
            failed.pop(ip, None)
            session.clear()
            session.permanent = True
            session["staff"] = True
            return redirect(safe_next(request.args.get("next", "")))
        else:
            failed[ip] = (0 if tries >= MAX_TRIES else tries) + 1, time.time()
            flash(_("Неверный пароль."))
    return render_template("admin_login.html")


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
def orders():
    with connect() as conn:
        found = load_orders(conn, limit=100)
    return render_template("admin_orders.html", orders=found)


@app.route("/reports")
def reports():
    with connect() as conn:
        make_reports(conn)
        rows = conn.execute(
            "SELECT r.report_id, r.created_at, r.orders_count, r.revenue, "
            "       MIN(o.created_at) "
            "FROM report r JOIN orders o ON o.report_id = r.report_id "
            "GROUP BY r.report_id ORDER BY r.report_id DESC").fetchall()
        pending = conn.execute("SELECT COUNT(*) FROM orders WHERE report_id IS NULL").fetchone()[0]
    return render_template("admin_reports.html", reports=rows, pending=pending, size=REPORT_SIZE)


def report_data(conn, report_id):
    head = conn.execute("SELECT report_id, created_at, orders_count, revenue FROM report "
                        "WHERE report_id = ?", (report_id,)).fetchone()
    if not head:
        abort(404)
    found = load_orders(conn, "WHERE o.report_id = ?", (report_id,))
    by_product = conn.execute(
        "SELECT p.name, SUM(i.qty), SUM(i.qty * i.unit_price) FROM order_item i "
        "JOIN orders o ON o.order_id = i.order_id "
        "JOIN product p ON p.product_code = i.product_code "
        "WHERE o.report_id = ? GROUP BY p.product_code ORDER BY 3 DESC", (report_id,)).fetchall()
    consumption = [(name, amount(-total, unit)) for name, unit, total in conn.execute(
        "SELECT g.name, g.unit, SUM(m.amount) FROM stock_move m "
        "JOIN ingredient g ON g.ingredient_id = m.ingredient_id "
        "JOIN orders o ON o.order_id = m.order_id "
        "WHERE o.report_id = ? GROUP BY g.ingredient_id ORDER BY g.name", (report_id,))]
    return head, found, by_product, consumption


@app.route("/reports/<int:report_id>")
def report(report_id):
    with connect() as conn:
        head, found, by_product, consumption = report_data(conn, report_id)
    return render_template("admin_report.html", head=head, orders=found, by_product=by_product,
                           consumption=consumption)


@app.route("/reports/<int:report_id>.pdf")
def report_pdf_file(report_id):
    with connect() as conn:
        data = report_data(conn, report_id)
    resp = make_response(report_pdf.build(*data))
    resp.headers["Content-Type"] = "application/pdf"
    disposition = "attachment" if request.args.get("download") else "inline"
    resp.headers["Content-Disposition"] = f'{disposition}; filename="report-{report_id}.pdf"'
    return resp


# ---------- склад ----------

@app.route("/stock")
def stock_page():
    with connect() as conn:
        items = conn.execute(
            "SELECT ingredient_id, name, unit, stock, low_level FROM ingredient "
            "ORDER BY stock > 0, stock >= low_level, name").fetchall()  # сначала закончившиеся, потом мало
        left = {r[0]: r[3] for r in items}
        recipes = {}
        for code, name, ing, ing_name, unit, need in conn.execute(
                "SELECT p.product_code, p.name, g.ingredient_id, g.name, g.unit, r.amount "
                "FROM recipe r JOIN product p ON p.product_code = r.product_code "
                "JOIN ingredient g ON g.ingredient_id = r.ingredient_id ORDER BY p.name, g.name"):
            rec = recipes.setdefault(code, {"name": name, "parts": [], "portions": None})
            rec["parts"].append(f"{tr(ing_name).lower()} {amount(need, unit)}")
            n = int(left[ing] // need)
            rec["portions"] = n if rec["portions"] is None else min(rec["portions"], n)
        moves = conn.execute(
            "SELECT m.created_at, g.name, g.unit, m.amount, m.note, m.order_id FROM stock_move m "
            "JOIN ingredient g ON g.ingredient_id = m.ingredient_id "
            "ORDER BY m.move_id DESC LIMIT 40").fetchall()
        plan = autostock.plan(conn)
        scans = autostock.recent_scans(conn)
    recipes = sorted(recipes.values(), key=lambda r: (r["portions"] > 0, r["portions"] >= 10, r["name"]))
    return render_template("admin_stock.html", items=items, recipes=recipes, moves=moves, units=UNITS,
                           plan=plan, scans=scans)


@app.post("/stock/scan/<int:scan_id>/undo")
def stock_scan_undo(scan_id):
    with connect() as conn:
        done = autostock.undo(conn, scan_id)
    flash(_("Фото №{id} отменено, склад вернули как было.", id=scan_id) if done else _("Это фото уже отменено."),
          "ok" if done else "message")
    return redirect(url_for("stock_page"))


@app.post("/stock/supply")
def stock_supply():
    ing = request.form.get("ingredient", type=int)
    qty = request.form.get("amount", type=float)
    unit = request.form.get("unit", "")
    minus = request.form.get("op") == "minus"  # «Списать»: испортилось, разлили, пересчёт
    if not ing or not qty or qty <= 0:
        flash(_("Выберите ингредиент и укажите количество."))
        return redirect(url_for("stock_page"))
    note = request.form.get("note", "").strip()
    with connect() as conn:
        row = conn.execute("SELECT name, unit, stock FROM ingredient WHERE ingredient_id = ?",
                           (ing,)).fetchone()
        if not row:
            abort(404)
        if (row[1], unit) in (("мл", "л"), ("г", "кг")):  # удобно вводить «6 л» — храним в мл и г
            qty *= 1000
        if minus and qty > row[2] + 1e-9:
            flash(_("Столько не списать: на складе {name} только {have}.", name=tr(row[0]).lower(), have=amount(row[2], row[1])))
            return redirect(url_for("stock_page"))
        supply(conn, ing, -qty if minus else qty, note or ("списание" if minus else "поставка"))
    if minus:
        flash(_("Списано: {name} −{qty}.", name=tr(row[0]).lower(), qty=amount(qty, row[1])), "ok")
    else:
        flash(_("Принято: {name} +{qty}.", name=tr(row[0]).lower(), qty=amount(qty, row[1])), "ok")
    return redirect(url_for("stock_page"))


@app.post("/stock/new")
def stock_new():
    name = request.form.get("name", "").strip()
    unit = request.form.get("unit")
    low = request.form.get("low_level", 0, type=float) or 0
    if not name or unit not in UNITS:
        flash(_("Укажите название и единицу."))
        return redirect(url_for("stock_page"))
    try:
        with connect() as conn:
            conn.execute("INSERT INTO ingredient (name, unit, stock, low_level) VALUES (?, ?, 0, ?)",
                         (name, unit, low))
    except sqlite3.IntegrityError:
        flash(_("«{name}» уже есть на складе.", name=name))
        return redirect(url_for("stock_page"))
    flash(_("Добавлен ингредиент «{name}». Теперь оформите его поставку.", name=name), "ok")
    return redirect(url_for("stock_page"))


if __name__ == "__main__":
    migrate()
    autostock.start()  # автосписание просрочки
    print(f"[персонал] http://localhost:{PORT} — пароль: STAFF_PASSWORD в .env", flush=True)
    app.run(host="127.0.0.1", port=PORT, load_dotenv=False)  # .env читает config.py
