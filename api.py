"""API склада и кассы + Telegram-бот. http://localhost:8002 (документация — /docs)

Этап 1:
  фото → JSON     POST /api/scan → черновик, POST /api/scan/{id}/confirm — провести по складу
  склад           GET  /api/stock, /api/reorder, /api/scans, POST /api/scan/{id}/undo
  касса (POS)     GET  /api/pos/menu, /api/pos/orders, POST /api/pos/sale
  бот             запускается здесь же, если в .env есть TELEGRAM_BOT_TOKEN
"""
import asyncio
import hmac
from contextlib import asynccontextmanager
from typing import Literal

import uvicorn
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Security, UploadFile
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, Field

import config
import autostock
import logistics
import bot
import pos
import stock
import vision
from common import connect
from common import migrate

PORT = 8002


@asynccontextmanager
async def lifespan(app):
    migrate()
    tg = bot.from_env()
    task = asyncio.create_task(tg.run()) if tg else None
    if not tg:
        print("[бот] выключен: нет TELEGRAM_BOT_TOKEN в .env", flush=True)
    yield
    if task:
        task.cancel()


API_KEY = config.ensure("API_KEY")  # касса и другие программы шлют его в заголовке X-API-Key
key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def check_key(request: Request, key: str | None = Security(key_header)):
    if request.url.path == "/api/health":
        return
    origin = request.headers.get("Origin")
    if origin and origin != str(request.base_url).rstrip("/"):  # браузер с чужой страницы (/docs — можно)
        raise HTTPException(403, "Запросы из браузера не принимаются")
    if not key or not hmac.compare_digest(key.encode(), API_KEY.encode()):
        raise HTTPException(401, "Нужен заголовок X-API-Key (значение API_KEY из .env)")


app = FastAPI(title="Кофейня: склад и касса", lifespan=lifespan, dependencies=[Depends(check_key)])


@app.get("/api/health")
def health():
    return {"vision": vision.provider(), "gemini_models": vision.GEMINI_MODELS,
            "bot": bool(bot.from_env())}


# ---------- склад ----------

@app.get("/api/stock")
def stock_list():
    with connect() as conn:
        plan = autostock.plan(conn)
        rows = conn.execute("SELECT ingredient_id, name, unit, stock, low_level FROM ingredient ORDER BY name")
        return [{"id": ing, "name": name, "unit": unit, "stock": have, "low_level": low,
                 "per_day": round(plan[ing]["per_day"], 2),
                 "days_left": plan[ing]["days_left"] and round(plan[ing]["days_left"], 1),
                 "expires": plan[ing]["expires"], "to_order": plan[ing]["order"]}
                for ing, name, unit, have, low in rows]


@app.get("/api/reorder")
def reorder():
    with connect() as conn:
        found = logistics.deliveries(conn)
    return {"deliveries": [
        {"supplier": d["supplier"], "date": d["date"] and d["date"].isoformat(), "km": d["km"],
         "cost": round(d["cost"]),
         "items": [{"name": r["name"], "qty": r["order"], "unit": r["unit"]} for r in d["items"]],
         "text": autostock.supplier_text(d["items"]) if d["items"] else ""} for d in found]}


@app.post("/api/scan")
def scan(photo: UploadFile = File(...), mode: Literal["supply", "count"] = Form("supply")):
    """Фото поставки или полки → черновик: что модель увидела. Склад меняется после /confirm."""
    try:
        scan_id = autostock.process(photo.file.read(), photo.filename or "photo.jpg", mode, "api")
    except vision.VisionError as e:
        raise HTTPException(502, str(e)) from e
    with connect() as conn:
        return {"id": scan_id, "text": autostock.draft_text(conn, scan_id),
                "lines": autostock.draft_lines(conn, scan_id)}


@app.post("/api/scan/{scan_id}/confirm")
def scan_confirm(scan_id: int):
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        text = autostock.confirm(conn, scan_id)
        if text is None:
            raise HTTPException(409, "Черновика нет или он уже проведён")
        return {"text": text, **autostock.get_scan(conn, scan_id)}


@app.get("/api/scans")
def scans(limit: int = 20):
    with connect() as conn:
        return autostock.recent_scans(conn, min(limit, 100))


@app.post("/api/scan/{scan_id}/undo")
def scan_undo(scan_id: int):
    with connect() as conn:
        if not autostock.get_scan(conn, scan_id):
            raise HTTPException(404, "Нет такого фото")
        return {"undone": autostock.undo(conn, scan_id)}


# ---------- касса ----------

@app.get("/api/pos/menu")
def pos_menu():
    with connect() as conn:
        return pos.menu(conn)


@app.get("/api/pos/orders")
def pos_orders(after_id: int = 0, limit: int = 50):
    with connect() as conn:
        return pos.orders_after(conn, after_id, min(limit, 200))


class SaleItem(BaseModel):
    code: str = Field(description="product_code, например LAT250")
    qty: int = Field(gt=0)
    sugar: int = Field(0, ge=0, le=3, description="ложек сахара")
    syrup: int | None = Field(None, description="addon_id сиропа")
    topping: int | None = Field(None, description="addon_id посыпки")
    milk: int | None = Field(None, description="milk_id альтернативного молока (нет — обычное)")


class Sale(BaseModel):
    external_id: str = Field(description="номер чека во внешней кассе — защищает от двойного списания")
    items: list[SaleItem]


@app.post("/api/pos/sale")
def pos_sale(sale: Sale):
    """Вебхук продажи из внешней кассы: списывает ингредиенты со склада."""
    with connect() as conn:
        known = {r[0] for r in conn.execute("SELECT product_code FROM product")}
        unknown = [i.code for i in sale.items if i.code not in known]
        if unknown:
            raise HTTPException(422, f"Нет таких товаров: {', '.join(unknown)}")
        status, missing = pos.record_sale(conn, sale.external_id, [i.model_dump() for i in sale.items])
    return {"status": status, "missing": [{**m, "need": stock.amount(m["need"], m["unit"]),
                                           "have": stock.amount(m["have"], m["unit"])} for m in missing]}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT)
