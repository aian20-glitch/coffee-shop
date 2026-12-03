"""Настройки из файла .env рядом с проектом (ключи API, токен бота).

Значения из .env важнее переменных окружения: так новый ключ Gemini в .env
перекрывает старый из ~/.zshrc.
"""
import os

ENV_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")


def load():
    if not os.path.exists(ENV_FILE):
        return
    with open(ENV_FILE, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            value = value.strip().strip('"').strip("'")
            if value:
                os.environ[key.strip()] = value


load()


def ensure(name, make=None):
    """Значение из .env; если его нет — создаёт случайное и дописывает в .env, чтобы пережило перезапуск."""
    import secrets
    value = os.environ.get(name)
    if value:
        return value
    value = make() if make else secrets.token_hex(32)
    with open(ENV_FILE, "a", encoding="utf-8") as f:
        f.write(f"\n{name}={value}\n")
    try:
        os.chmod(ENV_FILE, 0o600)
    except OSError:
        pass
    os.environ[name] = value
    return value
