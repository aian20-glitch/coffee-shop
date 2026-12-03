#!/bin/zsh
# Клиентский сайт — http://localhost:8000, персонал — http://localhost:8001,
# API склада и кассы + Telegram-бот — http://localhost:8002/docs
cd "$(dirname "$0")"
# первый запуск после git clone: база с меню, рецептами и складом, без клиентов и заказов
if [ ! -f qwe.db ]; then
  .venv/bin/python - <<'PY' || exit 1
import os, sqlite3
sql = open("seed.sql", encoding="utf-8").read()
if os.path.exists("qwe.db.new"):
    os.remove("qwe.db.new")
conn = sqlite3.connect("qwe.db.new")
conn.executescript(sql)
conn.close()
os.replace("qwe.db.new", "qwe.db")  # целиком или никак: при ошибке qwe.db не появится
PY
fi
.venv/bin/python admin.py &
ADMIN=$!
.venv/bin/python api.py &
API=$!
trap "kill $ADMIN $API 2>/dev/null" EXIT INT TERM
.venv/bin/python app.py
