import base64
import io
import json
import os
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

import config  # noqa: F401 — подхватывает .env
from i18n import _

# пробуем по очереди: своя из .env, потом самые дешёвые
GEMINI_MODELS = list(dict.fromkeys(m for m in (
    os.environ.get("GEMINI_MODEL"), "gemini-flash-lite-latest", "gemini-3.8-flash") if m))
MAX_SIDE = 1600  # больше модели не нужно, а токенов уходит меньше

MODES = {
    "supply": (
        "Это фото ПОСТАВКИ в кофейню: коробки, упаковки, бутылки или накладная/чек поставщика. "
        "Посчитай, сколько всего приехало каждого товара. Учитывай объём упаковки: "
        "6 пакетов молока по 1 л = 6000 мл, 2 пачки кофе по 1 кг = 2000 г, "
        "коробка стаканчиков 50 шт = 50. Если это накладная — бери количества из неё."
    ),
    "count": (
        "Это фото ПОЛКИ, коробки, ВИТРИНЫ или ХОЛОДИЛЬНИКА кофейни во время пересчёта. "
        "Оцени, сколько каждого товара сейчас физически лежит. "
        "Открытые упаковки оцени по уровню заполнения. "
        "Не упоминай товары, которых на фото не видно."
    ),
}

SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "ingredient": {"type": "string"},
                    "not_ours": {"type": "boolean"},
                    "seen_as": {"type": "string"},
                    "seen_as_en": {"type": "string"},
                    "qty": {"type": "number"},
                    "qty_sure": {"type": "boolean"},
                    "expires": {"type": "string"},
                    "confidence": {"type": "number"},
                },
                "required": ["ingredient", "not_ours", "seen_as", "seen_as_en", "qty", "qty_sure", "expires", "confidence"],
                "additionalProperties": False,
            },
        },
        "document": {"type": "boolean"},
        "comment": {"type": "string"},
        "comment_en": {"type": "string"},
    },
    "required": ["items", "document", "comment", "comment_en"],
    "additionalProperties": False,
}


class VisionError(Exception):
    pass


def provider():
    """'gemini' или None, если в .env нет GEMINI_API_KEY."""
    return "gemini" if os.environ.get("GEMINI_API_KEY") else None



def prepare(data, filename=""):
    """HEIC с айфона → JPEG, большие фото уменьшаем. → (bytes, mime)."""
    if filename.lower().endswith((".heic", ".heif")):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = os.path.join(tmp, "in.heic"), os.path.join(tmp, "out.jpg")
            with open(src, "wb") as f:
                f.write(data)
            subprocess.run(["sips", "-s", "format", "jpeg", src, "--out", dst],
                           check=True, capture_output=True)
            with open(dst, "rb") as f:
                data = f.read()
    from PIL import Image, ImageOps
    try:
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img).convert("RGB")
    except Exception as e:
        raise VisionError(_("Не получилось открыть фото.")) from e
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=88)
    return out.getvalue(), "image/jpeg"


def _prompt(mode, ingredients, today):
    lines = "\n".join(f"- {name} ({unit})" for name, unit in ingredients)
    return (
        f"{MODES[mode]}\n\n"
        f"Ингредиенты на складе кофейни (название и единица учёта):\n{lines}\n\n"
        "Сотрудник увидит твой ответ одной строкой на товар и подтвердит или поправит. "
        "Дай лучший вариант, но честно отметь, где ты не уверен.\n\n"
        "Для каждого товара на фото верни:\n"
        "- ingredient: название из списка выше, на которое это больше всего похоже; "
        "пустая строка — только если совсем непонятно, что это;\n"
        "- not_ours: true, если это явно не ингредиент из списка (салфетки, моющее, посуда);\n"
        "- seen_as: коротко, что видно на фото (марка, упаковка), до 8 слов;\n"
        "- seen_as_en: то же самое по-английски;\n"
        "- qty: общее количество в единице ингредиента (мл, г или шт). Если точно не видно — лучшая оценка "
        "(например, типичная коробка: 12 пакетов по 1 л);\n"
        "- qty_sure: true, только если количество прямо видно или написано (накладная, видны все упаковки, "
        "объём на упаковке); если это оценка — false;\n"
        f"- expires: срок годности с упаковки в формате ГГГГ-ММ-ДД, только если читается (сегодня {today}), "
        "иначе пустая строка;\n"
        "- confidence: от 0 до 1, насколько ты уверен и в товаре, и в количестве.\n"
        "Один ингредиент — одна строка (сложи одинаковые упаковки).\n"
        "document: true, если на фото документ (накладная, чек, счёт) — тогда количества из документа; "
        "false, если сами товары. В comment — одно короткое предложение, в comment_en — оно же по-английски."
    )


def _gemini_schema(node):
    """JSON Schema → схема Gemini (без additionalProperties)."""
    out = {"type": {"boolean": "BOOLEAN"}.get(node["type"], node["type"].upper())}
    if "properties" in node:
        out["properties"] = {k: _gemini_schema(v) for k, v in node["properties"].items()}
        out["required"] = node["required"]
    if "items" in node:
        out["items"] = _gemini_schema(node["items"])
    return out


def _gemini(image, mime, prompt):
    body = {
        "contents": [{"parts": [
            {"inline_data": {"mime_type": mime, "data": base64.b64encode(image).decode()}},
            {"text": prompt},
        ]}],
        "generationConfig": {"responseMimeType": "application/json",
                             "responseSchema": _gemini_schema(SCHEMA)},
    }
    answer, last = None, _("Gemini недоступен.")
    for model in GEMINI_MODELS:
        for attempt in range(2):
            req = urllib.request.Request(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                data=json.dumps(body).encode(),
                headers={"Content-Type": "application/json",
                         "x-goog-api-key": os.environ["GEMINI_API_KEY"]})
            try:
                with urllib.request.urlopen(req, timeout=45) as resp:
                    answer = json.load(resp)
                break
            except urllib.error.HTTPError as e:
                last = _("Gemini ответил ошибкой {code}.", code=e.code)
                if e.code == 429:
                    raise VisionError(_("У ключа Gemini закончился лимит запросов (квота). "
                                        "Подождите сброса лимита или включите оплату в Google AI Studio.")) from e
                if e.code in (401, 403):
                    raise VisionError(_("Gemini ответил ошибкой {code}. Проверьте GEMINI_API_KEY.", code=e.code)) from e
                if e.code == 400:
                    detail = json.loads(e.read() or b"{}").get("error", {}).get("message", "")
                    raise VisionError(f"{last} {detail}".strip()) from e
                if e.code == 404:  # модель закрыта — пробуем следующую
                    break
                time.sleep(2 * (attempt + 1))  # 429/500/503 — перегружен, ждём и повторяем
            except TimeoutError:
                last = _("Gemini не ответил за 45 секунд — похоже, перегружен. Попробуйте ещё раз.")
                break  # не ждём ещё раз ту же модель
            except urllib.error.URLError as e:
                if isinstance(e.reason, TimeoutError):
                    last = _("Gemini не ответил за 45 секунд — похоже, перегружен. Попробуйте ещё раз.")
                    break
                last = _("Нет связи с Gemini: {reason}.", reason=e.reason)
                break  # не ждём ещё раз ту же модель
        if answer:
            break
    if not answer:
        raise VisionError(last)
    try:
        text = answer["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError) as e:
        raise VisionError(_("Gemini не смог разобрать фото.")) from e
    return json.loads(text)


def recognize(image, mime, mode, ingredients, today):
    """ingredients: [(название, единица)]. → (провайдер, {"items": [...], "comment": str})."""
    who = provider()
    if not who:
        raise VisionError(_("Нет ключа для распознавания: задайте GEMINI_API_KEY в .env."))
    prompt = _prompt(mode, ingredients, today)
    try:
        result = _gemini(image, mime, prompt)
    except json.JSONDecodeError as e:
        raise VisionError(_("Модель вернула непонятный ответ.")) from e
    return who, result


def check():
    """Какие модели Gemini открыты для ключа и отвечают."""
    for model in GEMINI_MODELS + ["gemini-2.5-flash", "gemini-2.5-flash-lite"]:
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            data=json.dumps({"contents": [{"parts": [{"text": "ok"}]}]}).encode(),
            headers={"Content-Type": "application/json", "x-goog-api-key": os.environ["GEMINI_API_KEY"]})
        try:
            with urllib.request.urlopen(req, timeout=30):
                print(f"{model:28} работает")
        except urllib.error.HTTPError as e:
            msg = json.loads(e.read() or b"{}").get("error", {}).get("message", "")[:90]
            print(f"{model:28} {e.code} {msg}")
        except OSError as e:
            print(f"{model:28} нет ответа: {e}")


if __name__ == "__main__":
    import sys
    if "--check" in sys.argv:
        check()
