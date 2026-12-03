import asyncio
import os
import time

import httpx

import autostock
import i18n
import receiving
import stock
import vision
from i18n import _, tr
from common import connect

API = "https://api.telegram.org"
COUNT_WORDS = ("пересч", "полка", "витрин", "count", "shelf")
SESSION_TTL = 3 * 3600  # приёмку, брошенную на 3 часа, не продолжаем — следующее фото начнёт новую


def help_text():
    return _("Приёмка: пришлите фото накладной, потом фото товара — сверю, спрошу, чего не видно, "
             "приму на склад и подскажу, как разложить. Без накладной — просто фото товара.\n"
             "Пересчёт: фото полки с подписью «пересчёт».\n\n"
             "/stock — что заканчивается\n/order — заявки поставщикам\n/scans — последние фото\n/lang — English")


def kb(*rows):
    return {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in rows]}


def main_kb(scan_id):
    return kb([(_("✅ Подтвердить"), f"c:{scan_id}")], [(_("✏️ Изменить"), f"e:{scan_id}"), ("✖", f"x:{scan_id}")])


class Bot:
    def __init__(self, token, allowed, open_to_all=False):
        self.token = token
        self.allowed = allowed  # им же приходят уведомления «заканчивается» и «списано по сроку»
        self.open = open_to_all  # TELEGRAM_OPEN=1 — пользоваться ботом может любой
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(60, connect=10))
        self.offset = 0
        self.editing = {}      # chat → (scan_id, line_id, id сообщения-черновика, id подсказки)
        self.sessions = {}     # chat → {"scan": открытая приёмка, "card": id её карточки, "at": когда начали}
        self.low = None        # ингредиенты ниже минимума, о которых уже сказали
        self.last_move = None  # последняя строка журнала, которую видели

    async def call(self, method, **params):
        resp = await self.http.post(f"{API}/bot{self.token}/{method}", json=params)
        data = resp.json()
        if not data.get("ok"):
            raise RuntimeError(f"{method}: {data.get('description')}")
        return data["result"]

    async def send(self, chat_id, text, markup=None):
        return await self.call("sendMessage", chat_id=chat_id, text=text,
                               **({"reply_markup": markup} if markup else {}))

    async def edit(self, chat_id, message_id, text, markup=None):
        try:
            await self.call("editMessageText", chat_id=chat_id, message_id=message_id, text=text,
                            **({"reply_markup": markup} if markup else {}))
        except RuntimeError as e:
            if "not modified" not in str(e):
                raise

    async def delete(self, chat_id, *message_ids):
        for mid in message_ids:
            try:
                await self.call("deleteMessage", chat_id=chat_id, message_id=mid)
            except RuntimeError:
                pass  # старое сообщение — не страшно

    #входящие

    def can(self, chat):
        return self.open or chat in self.allowed

    async def run(self):
        me = await self.call("getMe")
        who = "всем" if self.open else sorted(self.allowed) or "никому — заполните TELEGRAM_ALLOWED"
        print(f"[бот] @{me['username']} слушает; доступ: {who}",
              flush=True)
        asyncio.create_task(self.watch())
        while True:
            try:
                updates = await self.call("getUpdates", offset=self.offset, timeout=50,
                                          allowed_updates=["message", "callback_query"])
            except (httpx.HTTPError, RuntimeError) as e:
                print(f"[бот] {e}", flush=True)
                await asyncio.sleep(5)
                continue
            for upd in updates:
                self.offset = upd["update_id"] + 1
                try:
                    await self.handle(upd)
                except Exception as e:  # noqa: BLE001 — один плохой апдейт не должен ронять бота
                    print(f"[бот] ошибка: {e}", flush=True)

    async def handle(self, upd):
        if "callback_query" in upd:
            return await self.on_button(upd["callback_query"])
        msg = upd.get("message") or {}
        chat = msg.get("chat", {}).get("id")
        if not chat:
            return
        if not self.can(chat):
            who = msg.get("from", {})
            print(f"[бот] нет доступа: chat id {chat} (@{who.get('username', '')} {who.get('first_name', '')})",
                  flush=True)
            return await self.send(chat, _("Нет доступа. Ваш chat id: {chat}", chat=chat))
        text = (msg.get("text") or "").strip()
        photo, doc = msg.get("photo"), msg.get("document")
        if photo or (doc and (doc.get("mime_type") or "").startswith("image/")):
            file_id = photo[-1]["file_id"] if photo else doc["file_id"]  # самое большое фото
            caption = (msg.get("caption") or "").lower()
            mode = "count" if any(w in caption for w in COUNT_WORDS) else "supply"
            return await self.on_photo(chat, file_id, (doc or {}).get("file_name") or "telegram.jpg", mode)
        command = text.split("@")[0].split()[0] if text.startswith("/") else ""
        if text and not command and chat in self.editing:
            return await self.on_edit_text(chat, msg["message_id"], text)
        if command == "/stock":
            return await self.send(chat, await asyncio.to_thread(stock_text))
        if command == "/order":
            for part in await asyncio.to_thread(order_texts):
                await self.send(chat, part)
            return
        if command == "/scans":
            return await self.send(chat, await asyncio.to_thread(scans_text))
        if command == "/lang":
            i18n.bot_lang = "en" if i18n.bot_lang == "ru" else "ru"
        await self.send(chat, help_text())

    async def on_photo(self, chat, file_id, name, mode):
        await self.call("sendChatAction", chat_id=chat, action="typing")
        info = await self.call("getFile", file_id=file_id)
        data = (await self.http.get(f"{API}/file/bot{self.token}/{info['file_path']}")).content
        session = self.session(chat) if mode == "supply" else None
        if chat in self.editing:  # прислали фото вместо ответа текстом — подсказка больше не нужна
            await self.delete(chat, self.editing.pop(chat)[3])
        try:
            scan_id = await asyncio.to_thread(autostock.process, data, name, mode, "телеграм",
                                              session and session["scan"])
        except vision.VisionError as e:
            return await self.send(chat, _("Не распознал: {e}", e=e))
        if mode == "count":
            with connect() as conn:
                text, lines = autostock.draft_text(conn, scan_id), autostock.draft_lines(conn, scan_id)
            return await self.send(chat, text, main_kb(scan_id) if lines else None)
        if session:  # карточка приёмки всегда последней в чате
            await self.delete(chat, session["card"])
        with connect() as conn:
            text, rows = receiving.card(conn, scan_id)
        sent = await self.send(chat, text, kb(*rows))
        self.sessions[chat] = {"scan": scan_id, "card": sent["message_id"],
                               "at": session["at"] if session else time.time()}

    def session(self, chat):
        """Открытая приёмка этого чата или None."""
        s = self.sessions.get(chat)
        if not s or time.time() - s["at"] > SESSION_TTL:
            return None
        with connect() as conn:
            row = conn.execute("SELECT status FROM scan WHERE scan_id = ?", (s["scan"],)).fetchone()
        return s if row == ("draft",) else None

    def card(self, conn, scan_id):
        """Текст и кнопки черновика: приёмка — карточка со сверкой, пересчёт — как раньше."""
        if conn.execute("SELECT mode FROM scan WHERE scan_id = ?", (scan_id,)).fetchone()[0] == "count":
            return autostock.draft_text(conn, scan_id), main_kb(scan_id)
        text, rows = receiving.card(conn, scan_id)
        return text, kb(*rows)

    # ---------- кнопки ----------

    async def on_button(self, query):
        chat = query["message"]["chat"]["id"]
        await self.call("answerCallbackQuery", callback_query_id=query["id"])
        if not self.can(chat):
            return
        mid = query["message"]["message_id"]
        action, *args = query.get("data", "").split(":")
        arg = int(args[0])
        after = []  # сообщения после итога приёмки: претензии поставщикам
        with connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if action != "u" and not self.is_draft(conn, action, arg):
                return  # уже проведено или отменено — старая кнопка ничего не меняет
            if action == "c":  # провести черновик
                self.editing.pop(chat, None)
                self.sessions.pop(chat, None)
                text = autostock.confirm(conn, arg)
                if text is None:  # уже проведено — второе нажатие ничего не меняет
                    return
                mode = conn.execute("SELECT mode FROM scan WHERE scan_id = ?", (arg,)).fetchone()[0]
                if mode == "supply":
                    where = receiving.placement(conn, arg)
                    text += "\n\n" + where if where else ""
                    after = receiving.claims(conn, arg)
                    if after:
                        text += "\n\n" + _("Расхождения с накладной — ниже, можно переслать поставщику.")
                markup = kb([(_("Отменить"), f"u:{arg}")])
            elif action == "s":  # всё приехало по накладной
                receiving.all_as_invoice(conn, arg)
                text, markup = self.card(conn, arg)
            elif action == "a":  # ответ на вопрос приёмки
                scan_id = conn.execute("SELECT scan_id FROM scan_line WHERE line_id = ?", (arg,)).fetchone()[0]
                receiving.answer(conn, arg, args[1])
                text, markup = self.card(conn, scan_id)
            elif action == "e":  # список строк для правки
                mode = conn.execute("SELECT mode FROM scan WHERE scan_id = ?", (arg,)).fetchone()[0]
                lines = autostock.draft_lines(conn, arg)
                text = self.card(conn, arg)[0] + "\n\n" + _("Что поправить?")
                markup = kb(*[[(receiving.label(l) if mode == "supply" else
                                f"✏️ {autostock.line_text(l, mode)[:40]}", f"l:{l['id']}")] for l in lines],
                            [(_("⬅ Назад"), f"b:{arg}")])
            elif action == "b":  # назад к черновику
                self.editing.pop(chat, None)
                text, markup = self.card(conn, arg)
            elif action in ("l", "d"):  # правим одну строку (d — только срок) — дальше ждём текст
                text = None
                scan_id = conn.execute("SELECT scan_id FROM scan_line WHERE line_id = ?", (arg,)).fetchone()[0]
            elif action == "x":  # выбросить черновик
                self.editing.pop(chat, None)
                self.sessions.pop(chat, None)
                autostock.undo(conn, arg)
                text, markup = _("✖ №{id} отменено.", id=arg), None
            elif action == "u":  # отменить проведённое
                done = autostock.undo(conn, arg)
                text, markup = query["message"]["text"] + ("\n" + _("↩︎ Отменено.") if done else ""), None
            else:
                return
        if action in ("l", "d"):
            prompt = await self.send(chat, _("Какой срок годности? Например: 01.06.2027\nнет — если срока на упаковке нет")
                                     if action == "d" else
                                     _("Сколько? Например: 6 л\nМожно с названием: миндальное 6 л\n"
                                       "Срок: до 01.06.2027\n0 — убрать"))
            self.editing[chat] = (scan_id, arg, mid, prompt["message_id"])
            return
        await self.edit(chat, mid, text, markup)
        for part in after:
            await self.send(chat, part)

    @staticmethod
    def is_draft(conn, action, arg):
        """Кнопка относится к черновику? arg — scan_id, а у «a», «l» и «d» — line_id."""
        if action in ("a", "l", "d"):
            row = conn.execute("SELECT s.status FROM scan_line l JOIN scan s ON s.scan_id = l.scan_id "
                               "WHERE l.line_id = ?", (arg,)).fetchone()
        else:
            row = conn.execute("SELECT status FROM scan WHERE scan_id = ?", (arg,)).fetchone()
        return row == ("draft",)

    async def on_edit_text(self, chat, user_mid, text):
        scan_id, line_id, draft_mid, prompt_mid = self.editing[chat]
        with connect() as conn:
            if not conn.execute("SELECT 1 FROM scan WHERE scan_id = ? AND status = 'draft'", (scan_id,)).fetchone():
                self.editing.pop(chat, None)
                return
            error = autostock.edit_line(conn, line_id, text)
            draft, markup = self.card(conn, scan_id)
        if error:
            await self.delete(chat, user_mid)
            return await self.edit(chat, prompt_mid, error + "\n" + _("0 — убрать"))
        self.editing.pop(chat, None)
        await self.delete(chat, user_mid, prompt_mid)  # в чате остаётся только черновик
        await self.edit(chat, draft_mid, draft, markup)

    # ---------- уведомления ----------

    async def watch(self):
        """Раз в минуту: что опустилось ниже минимума и что списали по сроку."""
        while True:
            try:
                for text in await asyncio.to_thread(self.news):
                    for chat in self.allowed:
                        await self.send(chat, text)
            except Exception as e:  # noqa: BLE001
                print(f"[бот] уведомления: {e}", flush=True)
            await asyncio.sleep(60)

    def news(self):
        out = []
        with connect() as conn:
            low = {name: (have, unit) for name, unit, have, lowest in conn.execute(
                "SELECT name, unit, stock, low_level FROM ingredient") if have < lowest}
            last = conn.execute("SELECT COALESCE(MAX(move_id), 0) FROM stock_move").fetchone()[0]
            if self.last_move is not None:
                for name, unit, qty in conn.execute(
                        "SELECT g.name, g.unit, m.amount FROM stock_move m "
                        "JOIN ingredient g ON g.ingredient_id = m.ingredient_id "
                        "WHERE m.move_id > ? AND m.note LIKE 'просрочено%'", (self.last_move,)):
                    out.append(_("🗑 Просрочка списана: {name} {qty}", name=tr(name).lower(), qty=stock.amount(-qty, unit)))
        if self.low is not None:
            new = sorted(set(low) - self.low)
            if new:
                out.append(_("⚠️ Заканчивается: ") + ", ".join(
                    f"{tr(n).lower()} {stock.amount(low[n][0], low[n][1])}" for n in new) + "\n/order")
        self.low, self.last_move = set(low), last
        return out


def stock_text():
    with connect() as conn:
        plan = autostock.plan(conn)
        rows = conn.execute("SELECT ingredient_id, name, unit, stock, low_level FROM ingredient "
                            "ORDER BY stock > 0, stock >= low_level, name").fetchall()
    lines = [f"• {tr(name)}: {stock.amount(have, unit)}" for ing, name, unit, have, low in rows
             if have < low or (plan[ing]["days_left"] is not None and plan[ing]["days_left"] < 2)]
    return _("Заканчивается:") + "\n" + "\n".join(lines) if lines else _("Всего хватает.")


def order_texts():
    """По одной заявке на поставщика — каждую можно переслать ему как есть."""
    with connect() as conn:
        found = autostock.orders_by_supplier(conn)
    return [f"📦 {tr(who)}\n\n{text}" for who, text in found] or [_("Заказывать нечего.")]


def scans_text():
    with connect() as conn:
        scans = autostock.recent_scans(conn, 5)
    if not scans:
        return _("Фото ещё не было.")
    status = {"applied": "", "undone": " ✖", "error": " " + _("ошибка"), "pending": " …", "draft": " " + _("ждёт ✅")}
    return "\n".join(
        f"№{s['id']} {s['at'][5:16]}{status[s['status']]}: "
        + (autostock.changes_text(s["applied"]) or "; ".join(s["draft"]) or s["error"] or "—")
        for s in scans)


def from_env():
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        return None
    allowed = {int(x) for x in os.environ.get("TELEGRAM_ALLOWED", "").replace(" ", "").split(",") if x}
    return Bot(token, allowed, os.environ.get("TELEGRAM_OPEN", "") in ("1", "true", "yes"))
