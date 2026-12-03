"""Русский / English. Ключ — сама русская строка, так шаблоны остаются читаемыми.
В шаблонах:  {{ _("Склад") }}, {{ _("Отчёт №{id}", id=5) }}, {{ name | tr }}
В сайтах язык — cookie «lang» (/lang/en, /lang/ru). У бота — команда /lang, по умолчанию BOT_LANG из .env.
"""
import os
import re
from flask import has_request_context, redirect, request
LANGS = ("ru", "en")
import config  # noqa: E402,F401 — читает .env, чтобы BOT_LANG был виден уже здесь
bot_lang = os.environ.get("BOT_LANG", "ru")
# названия из базы: товары, ингредиенты, добавки, молоко, поставщики, сахар
NAMES = {
    "Латте": "Latte", "Американо": "Americano", "Капучино": "Cappuccino", "Круассан": "Croissant",
    "Флэт уайт": "Flat white", "Раф": "Raf", "Мокко": "Mocha", "Эспрессо": "Espresso",
    "Чай чёрный": "Black tea", "Чай зелёный": "Green tea", "Матча латте": "Matcha latte", "Какао": "Cocoa",
    "Маффин": "Muffin", "Чизкейк": "Cheesecake", "Сэндвич": "Sandwich",
    "Кофе в зёрнах": "Coffee beans", "Молоко": "Milk", "Сливки": "Cream", "Сахар": "Sugar", "Матча": "Matcha",
    "Какао-порошок": "Cocoa powder", "Стаканчик": "Cup", "Сироп ваниль": "Vanilla syrup",
    "Сироп карамель": "Caramel syrup", "Сироп лесной орех": "Hazelnut syrup", "Сироп кокос": "Coconut syrup",
    "Корица": "Cinnamon", "Шоколадная крошка": "Chocolate chips", "Кокосовая стружка": "Coconut flakes",
    "Молоко овсяное": "Oat milk", "Молоко миндальное": "Almond milk", "Молоко безлактозное": "Lactose-free milk",
    "Ваниль": "Vanilla", "Карамель": "Caramel", "Лесной орех": "Hazelnut", "Кокос": "Coconut",
    "Овсяное": "Oat", "Миндальное": "Almond", "Безлактозное": "Lactose-free",
    "Молочная ферма": "Dairy farm", "Пекарня": "Bakery", "Кофе и бакалея": "Coffee & dry goods",
    "Без сахара": "No sugar", "1 ложка": "1 spoon", "2 ложки": "2 spoons", "3 ложки": "3 spoons",
    "телеграм": "Telegram", "загрузка": "upload", "камера": "camera",
}
EN = {
    "Вход для персонала": "Staff sign-in", "Пароль": "Password", "Неверный пароль.": "Wrong password.",
    "Слишком много попыток. Подождите {sec} с.": "Too many attempts. Wait {sec} s.",
    # шапка и общее
    "Кофейня": "Café", "персонал": "staff", "Кофейня · персонал": "Café · staff",
    "Заказы": "Orders", "Склад": "Inventory", "Бухгалтерия": "Accounting",
    "Выйти": "Log out", "Корзина": "Cart", "Итого": "Total", "Отмена": "Cancel",
    "мл": "ml",
    # меню
    "Кофе и напитки": "Coffee & drinks", "Поесть": "Food",
    "Сейчас всё разобрали — скоро пополним запасы.": "Everything is sold out — we'll restock soon.",
    "В корзину · {n}": "To cart · {n}", "Сахар": "Sugar", "Сироп": "Syrup", "Посыпка": "Topping",
    "Молоко": "Milk", "Обычное": "Regular", "Без сиропа": "No syrup", "Без посыпки": "No topping",
    "Добавить": "Add",
    # корзина и вход
    "Пока пусто.": "Nothing here yet.", "Вернуться в меню": "Back to menu",
    "Пока вы выбирали, закончилось: {missing}. Уменьшите количество или уберите позицию.":
        "Sold out while you were choosing: {missing}. Reduce the quantity or remove the item.",
    "Оформить заказ · {total}": "Place order · {total}",
    "Заказ": "Order", "Принят {at}. Готовит бариста": "Accepted {at}. Your barista is",
    "← Заказать ещё": "← Order more", "Через {n} с — на главный экран": "Back to the start screen in {n} s", "Имя": "Name", "Дальше": "Next", "Это не я": "Not me",
    "Не хватает на складе: {missing}. Выберите что-нибудь другое.":
        "Out of stock: {missing}. Please choose something else.",
    "Больше нет: не хватает на складе — {missing}.": "No more left: out of stock — {missing}.",
    "Введите номер полностью, например +7 701 111 22 33.": "Enter the full number, e.g. +7 701 111 22 33.",
    "Не удалось сохранить клиента: {e}": "Could not save the customer: {e}",
    "Не хватает на складе: {missing}. Уберите позицию из корзины.":
        "Out of stock: {missing}. Remove the item from the cart.",
    "Не удалось сохранить заказ: {e}": "Could not save the order: {e}",
    "сахар {s}": "sugar {s}", "сироп «{s}»": "{s} syrup", "{m} молоко": "{m} milk",
    "Отсканируйте телефоном": "Scan with your phone",
    "Откройте камеру и наведите на код. На телефоне введите номер — и вы внутри. "
    "В следующий раз телефон вас запомнит.":
        "Open the camera and point it at the code. Enter your number on the phone and you're in. "
        "Next time your phone will remember you.",
    "Телефон и компьютер должны быть в одной Wi-Fi сети.": "The phone and computer must be on the same Wi-Fi.",
    "Нет телефона под рукой? Войти здесь": "No phone at hand? Log in here",
    "QR устарел": "QR code expired",
    "Обновите страницу корзины на компьютере и отсканируйте код ещё раз.":
        "Refresh the cart page on the computer and scan the code again.",
    "Готово ✓": "Done ✓",
    "Вы вошли. Вернитесь к экрану с корзиной — заказ можно оформлять.":
        "You're logged in. Go back to the cart screen to place the order.",
    "Это вы?": "Is this you?", "Войти": "Log in", "Как вас зовут?": "What's your name?",
    "Номер {phone} у нас впервые — создадим аккаунт.": "Number {phone} is new to us — let's create an account.",
    "Готово": "Done", "Вход": "Log in", "Введите номер телефона.": "Enter your phone number.",
    # заказы и отчёты
    "последние 100 · обновляется каждые 10 секунд": "last 100 · refreshes every 10 seconds",
    "№": "#", "Время": "Time", "Клиент": "Customer", "Бариста": "Barista", "Состав": "Items", "Сумма": "Amount",
    "Каждые {size} заказов отчёт уходит бухгалтеру автоматически.":
        "Every {size} orders a report goes to the accountant automatically.",
    "Сейчас в очереди": "Queued now", "из {size}": "of {size}",
    "Отчёт": "Report", "Отправлен": "Sent", "Период": "Period", "Выручка": "Revenue",
    "← Все отчёты": "← All reports", "Отчёт №{id}": "Report #{id}", "отправлен {at}": "sent {at}",
    "Открыть PDF": "Open PDF", "Скачать PDF": "Download PDF", "Средний чек": "Average check",
    "По товарам": "By product", "Товар": "Product", "Продано": "Sold", "Расход склада": "Stock used",
    "Ингредиент": "Ingredient", "Списано": "Used",
    # склад
    "Последние фото": "Recent photos",
    "поставка": "delivery", "пересчёт": "count", "ждёт подтверждения в боте": "waiting for confirmation in the bot",
    "ничего не принято": "nothing accepted", "расхождений нет": "no discrepancies", "совпало: {n}": "matched: {n}",
    "не принято": "not accepted", "Отменить": "Undo", "отменено": "undone", "до {d}": "until {d}",
    "Фото №{id}": "Photo #{id}",
    "Остатки": "Stock levels", "Осталось": "Left", "Минимум надо": "Minimum", "Ближайший срок": "Nearest expiry",
    "заканчивается": "running low", "нет в наличии": "out of stock", "в заявке": "on order",
    "Хватит на": "Enough for", "На одну порцию": "Per serving", "Порций": "Servings",
    "Ингредиенты списываются сами: по каждому заказу (сахар 5 г на ложку, сиропы и посыпки, если их выбрали) "
    "и по истечении срока годности. Расходуем по порядку: сначала то, что раньше испортится. "
    "Если чего-то не хватает, товар или добавка в меню становятся недоступны.":
        "Ingredients are deducted automatically: with every order (5 g of sugar per spoon, syrups and toppings "
        "if chosen) and when they expire. Stock is used first-expired-first-out. "
        "If something runs out, the product or add-on disappears from the menu.",
    "Движение": "Stock movements", "Количество": "Quantity", "Основание": "Reason", "заказ №{id}": "order #{id}",
    "Вручную: если фото не помогло": "Manually: if the photo didn't work",
    "Поставка или списание": "Delivery or write-off", "Ингредиент…": "Ingredient…",
    "{name} — сейчас {have}": "{name} — now {have}", "Сколько": "Quantity", "Комментарий": "Comment",
    "Принять на склад": "Receive", "Списать": "Write off", "Новый ингредиент": "New ingredient",
    "Название": "Name", "Минимум надо (в мл, г или шт)": "Minimum (in ml, g or pcs)",
    "Фото №{id} отменено, склад вернули как было.": "Photo #{id} undone, stock restored.",
    "Это фото уже отменено.": "This photo has already been undone.",
    "Выберите ингредиент и укажите количество.": "Choose an ingredient and enter a quantity.",
    "Столько не списать: на складе {name} только {have}.": "Can't write off that much: only {have} of {name} in stock.",
    "Списано: {name} −{qty}.": "Written off: {name} −{qty}.", "Принято: {name} +{qty}.": "Received: {name} +{qty}.",
    "Укажите название и единицу.": "Enter a name and a unit.", "«{name}» уже есть на складе.": "“{name}” already exists.",
    "Добавлен ингредиент «{name}». Теперь оформите его поставку.": "Added “{name}”. Now record its delivery.",
    # дни недели
    "пн": "Mon", "вт": "Tue", "ср": "Wed", "чт": "Thu", "пт": "Fri", "сб": "Sat", "вс": "Sun",

    "кг": "kg",
    "не понял, что это": "not recognised", "количество 0": "quantity 0",
    "срок годности уже прошёл": "already expired",
    # фото накладных и бот
    " (по складу {have})": " (system says {have})", ": ничего со склада не нашёл.": ": no stock items found.",
    "Здравствуйте! Заявка от кофейни на поставку {when}:": "Hello! Café order for delivery on {when}:",
    "Спасибо!": "Thank you!", "Поставка №{id}": "Delivery #{id}", "Пересчёт №{id}": "Count #{id}",
    "Напишите название и количество, пример: миндальное 6 л": "Write a name and quantity, e.g. almond 6 l",
    "Не нашёл такой товар на складе": "No such item in stock", "Не понял. Пример: {ex}": "Didn't get it. Example: {ex}",
    "С единицей, пример: {ex}": "With a unit, e.g. {ex}", "Считаем в «{unit}», пример: {ex}": "We count in {unit}, e.g. {ex}",
    "Не принято: ": "Not accepted: ", "непонятный товар": "unknown item", "г": "g", "шт": "pcs",
    "0 — убрать": "0 — remove", "Всего хватает.": "Everything is in stock.", "Заказывать нечего.": "Nothing to order.",
    "Заканчивается:": "Running low:", "⚠️ Заканчивается: ": "⚠️ Running low: ",
    "Не распознал: {e}": "Couldn't read it: {e}", "Нет доступа. Ваш chat id: {chat}": "No access. Your chat id: {chat}",
    "Приёмка: пришлите фото накладной, потом фото товара — сверю, спрошу, чего не видно, "
    "приму на склад и подскажу, как разложить. Без накладной — просто фото товара.\n"
    "Пересчёт: фото полки с подписью «пересчёт».\n\n"
    "/stock — что заканчивается\n/order — заявки поставщикам\n/scans — последние фото\n/lang — English":
        "Receiving: send a photo of the invoice, then photos of the goods — I'll compare them, ask about "
        "anything I can't see, add it to stock and tell you where to put it. No invoice — just photos of the goods.\n"
        "Stock count: a shelf photo captioned “count”.\n\n"
        "/stock — what is running low\n/order — supplier orders\n/scans — recent photos\n/lang — Русский",
    "Сколько? Например: 6 л\nМожно с названием: миндальное 6 л\nСрок: до 01.06.2027\n0 — убрать":
        "How much? E.g. 6 l\nOr with a name: almond 6 l\nDate: until 01.06.2027\n0 — remove",
    "Какой срок годности? Например: 01.06.2027\nнет — если срока на упаковке нет":
        "What is the best-before date? E.g. 01.06.2027\nno — if there is no date on the pack",
    "⚠️ срок истёк {d}": "⚠️ expired {d}",
    "⚠️ {name}: на упаковке срок до {d} — он уже прошёл. Что делаем?":
        "⚠️ {name}: the pack says best before {d}, and that date has passed. What should we do?",
    "Не принимать": "Don't accept", "{name} — не берём": "{name} — not taking it", "✏️ Написать срок": "✏️ Type the date",
    "Срока на упаковке нет": "No date on the pack", "Не понял дату. Пример: 01.06.2027": "Didn't get the date. Example: 01.06.2027",
    "Фото ещё не было.": "No photos yet.", "Что поправить?": "What should I fix?", "ждёт ✅": "awaiting ✅",
    "ошибка": "error", "↩︎ Отменено.": "↩︎ Undone.", "✅ Подтвердить": "✅ Confirm", "✏️ Изменить": "✏️ Edit",
    "✖ №{id} отменено.": "✖ #{id} discarded.", "⬅ Назад": "⬅ Back",
    "🗑 Просрочка списана: {name} {qty}": "🗑 Expired and written off: {name} {qty}",
    # приёмка: накладная → фото товара → сверка (receiving.py)
    "Расхождения с накладной — ниже, можно переслать поставщику.":
        "Invoice discrepancies are below — you can forward them to the supplier.",
    "Приёмка №{id} · сверка с накладной": "Receiving #{id} · checked against the invoice",
    "Накладная №{id}:": "Invoice #{id}:", "{qty} по накладной": "{qty} on the invoice",
    "Теперь пришлите фото товара — сверю с накладной. Можно несколько фото.":
        "Now send photos of the goods — I'll check them against the invoice. Several photos are fine.",
    "✅ Всё приехало по накладной": "✅ Everything arrived as invoiced",
    "На последнем фото товаров со склада не нашёл.": "No stock items on the last photo.",
    "{name} — {qty} вместо {exp} ({sign}{diff})": "{name} — {qty} instead of {exp} ({sign}{diff})",
    "{name} — {exp} по накладной, на фото не вижу": "{name} — {exp} on the invoice, not on the photos",
    "{name} — на фото ≈{qty}, по накладной {exp}": "{name} — ≈{qty} on the photos, {exp} on the invoice",
    "{name} — {qty}, нет в накладной": "{name} — {qty}, not on the invoice",
    "{name} — нет в накладной, не берём": "{name} — not on the invoice, rejected",
    "{name} — не привезли ({exp} по накладной)": "{name} — not delivered ({exp} on the invoice)",
    "Осталось вопросов: {n}": "Questions left: {n}",
    "Или пришлите ещё фото товара.": "Or send more photos of the goods.",
    "Что это: «{name}»?": "What is “{name}”?", "Не наше — убрать": "Not ours — remove",
    "✏️ Написать, что это": "✏️ Type what it is", "✏️ Другое количество": "✏️ Other amount",
    "{name}: в накладной {exp}, а на фото не вижу. Приехало?":
        "{name}: {exp} on the invoice, but I can't see it on the photos. Did it arrive?",
    "Да, {exp}": "Yes, {exp}", "Не привезли": "Not delivered",
    "{name}: на фото ≈{qty}, в накладной {exp}. Сколько на самом деле?":
        "{name}: ≈{qty} on the photos, {exp} on the invoice. How much really arrived?",
    "{exp}, как в накладной": "{exp}, as invoiced", "≈{qty}, как на фото": "≈{qty}, as on the photos",
    "{name} {qty} — этого нет в накладной. Принимаем?": "{name} {qty} is not on the invoice. Accept it?",
    "Принять": "Accept", "Не берём": "Reject",
    "Всё сходится с накладной.": "Everything matches the invoice.",
    "Расхождений: {n}. Принять на склад то, что приехало?": "Discrepancies: {n}. Add what arrived to stock?",
    "Есть накладная? Пришлите фото — сверю.": "Have an invoice? Send a photo and I'll check against it.",
    "✅ Принять на склад": "✅ Add to stock",
    "Как разложить:": "Where to put it:",
    "❄️ Холодильник": "❄️ Fridge", "🥐 Витрина": "🥐 Display case", "🍯 Бар": "🍯 Bar",
    "🥤 У кассы": "🥤 By the till", "📦 Сухой склад": "📦 Dry storage",
    "вперёд: срок раньше, до {d}": "to the front: expires sooner, {d}",
    "назад, вперёд старое (до {d})": "to the back, older stock in front (until {d})",
    "назад, вперёд старое": "to the back, older stock in front",
    "Поставщику": "To the supplier",
    "Здравствуйте! По поставке {d} есть расхождения с накладной:":
        "Hello! The delivery on {d} does not match the invoice:",
    "{name}: по накладной {exp}, не привезли": "{name}: {exp} invoiced, not delivered",
    "{name}: по накладной {exp}, приехало {qty} ({sign}{diff})": "{name}: {exp} invoiced, {qty} arrived ({sign}{diff})",
    "{name}: нет в накладной — не приняли, заберите": "{name}: not on the invoice — rejected, please collect it",
    "{name}: нет в накладной, привезли {qty} — приняли, добавьте в счёт":
        "{name}: not on the invoice, {qty} delivered — accepted, please add it to the bill",
    "Пожалуйста, скорректируйте счёт или довезите. Спасибо!":
        "Please correct the bill or deliver the rest. Thank you!",
    # ошибки распознавания фото (vision.py)
    "Не получилось открыть фото.": "Couldn't open the photo.",
    "Gemini недоступен.": "Gemini is unavailable.",
    "Gemini ответил ошибкой {code}.": "Gemini returned error {code}.",
    "Gemini ответил ошибкой {code}. Проверьте GEMINI_API_KEY.": "Gemini returned error {code}. Check GEMINI_API_KEY.",
    "У ключа Gemini закончился лимит запросов (квота). Подождите сброса лимита или включите оплату в Google AI Studio.":
        "The Gemini key is out of quota. Wait for the limit to reset or enable billing in Google AI Studio.",
    "Gemini не ответил за 45 секунд — похоже, перегружен. Попробуйте ещё раз.":
        "Gemini didn't answer within 45 seconds — it seems overloaded. Please try again.",
    "Нет связи с Gemini: {reason}.": "No connection to Gemini: {reason}.",
    "Gemini не смог разобрать фото.": "Gemini couldn't read the photo.",
    "Нет ключа для распознавания: задайте GEMINI_API_KEY в .env.": "No recognition key: set GEMINI_API_KEY in .env.",
    "Модель вернула непонятный ответ.": "The model returned an unreadable answer.",
}
DAYS_RU = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
UNITS_EN = {"мл": "ml", "л": "l", "г": "g", "кг": "kg", "шт": "pcs"}
NOTE_RULES = [  # журнал склада
    (re.compile(r"^заказ$"), "order"),
    (re.compile(r"^поставка по фото №(\d+)$"), r"delivery, photo #\1"),
    (re.compile(r"^пересчёт по фото №(\d+): недостача$"), r"count, photo #\1: shortage"),
    (re.compile(r"^пересчёт по фото №(\d+): излишек$"), r"count, photo #\1: surplus"),
    (re.compile(r"^отмена фото №(\d+)$"), r"photo #\1 undone"),
    (re.compile(r"^просрочено \(годен до (.+)\)$"), r"expired (best before \1)"),
    (re.compile(r"^продажа POS №(.+)$"), r"POS sale #\1"),
    (re.compile(r"^начальный остаток$"), "opening stock"),
    (re.compile(r"^поставка$"), "delivery"), (re.compile(r"^списание$"), "write-off"),
]
def lang():
    if has_request_context():
        value = request.cookies.get("lang")
        return value if value in LANGS else "ru"
    return bot_lang
def _(text, **kw):
    out = EN.get(text, text) if lang() == "en" else text
    return out.format(**kw) if kw else out
def tr(name):
    """Название из базы на текущем языке."""
    if not name or lang() != "en":
        return name
    return NAMES.get(name, name)
def pick(ru, en=None):
    """Текст, который модель прислала на двух языках: английский, если он есть и выбран."""
    return en if en and lang() == "en" else ru
def note(text):
    if lang() != "en" or not text:
        return text
    for rule, repl in NOTE_RULES:
        if rule.match(text):
            return rule.sub(repl, text)
    return text
def weekday(d):
    return _(DAYS_RU[d.weekday()])
def install(app):
    """Подключает _ и фильтры к Flask-сайту и добавляет /lang/<код>."""
    app.jinja_env.globals.update(_=_, lang=lang, pick=pick)
    app.add_template_filter(tr)
    app.add_template_filter(note)
    app.add_template_filter(weekday)
    @app.route("/lang/<code>")
    def set_lang(code):
        resp = redirect(request.referrer or "/")
        if code in LANGS:
            resp.set_cookie("lang", code, max_age=365 * 24 * 3600, samesite="Lax")
        return resp
