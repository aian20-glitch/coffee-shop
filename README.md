# Coffee Shop

Ordering and inventory system for a small coffee shop, built on one SQLite database.

- **Customer site** (port 8000): menu with drink options (sugar, syrup, topping, milk), cart, login by phone number via a QR code scanned with the phone, order confirmation. Drinks and add-ons that are out of stock are disabled automatically.
- **Staff site** (port 8001, password protected): orders, inventory, accounting. Every 10 orders become a report with a PDF.
- **Inventory**: each order deducts ingredients by recipe; stock is kept in lots with expiry dates (FIFO, expired lots written off); a weekday-based demand forecast suggests what to order from each supplier on its delivery days.
- **Telegram bot**: receiving a delivery — a photo of the invoice, then photos of the goods; Gemini reads items, quantities and expiry dates, the bot compares them and asks only about lines that don't match, then puts the delivery into stock. Also `/stock`, `/order`, `/scans`, `/lang`, and low-stock notifications.
- **REST API** (port 8002, FastAPI, `X-API-Key`): stock, reorder plan, photo scans and a POS endpoint for external cash registers. Docs at `/docs`.

Russian and English interface on both sites and in the bot.

## Run

Requires Python 3.11+.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env        # add GEMINI_API_KEY and TELEGRAM_BOT_TOKEN
./run_web.sh
```

On the first run `qwe.db` is created from `seed.sql` (menu, recipes, ingredients, suppliers, staff; no customers or orders), and the staff password is generated into `.env` as `STAFF_PASSWORD`.

- Customer site: http://localhost:8000
- Staff site: http://localhost:8001
- API: http://localhost:8002/docs

The customer site listens on all interfaces so a phone on the same Wi-Fi can open the QR login link.

## Files

| File | What it does |
|---|---|
| `app.py` | Customer site (Flask) |
| `admin.py` | Staff site (Flask) |
| `api.py` | REST API (FastAPI); starts the Telegram bot |
| `bot.py` | Telegram bot (Bot API over httpx, long polling) |
| `vision.py` | Photo → JSON with Gemini |
| `autostock.py` | Applies a recognized photo to the stock, with undo |
| `receiving.py` | Line-by-line check of a delivery in the bot |
| `stock.py` | Ingredients, recipes, stock movements, lots |
| `logistics.py` | Demand forecast and supplier order plan |
| `pos.py` | Sales from external cash registers |
| `report_pdf.py` | PDF for accounting reports |
| `i18n.py` | Russian / English strings |
| `common.py`, `config.py` | Database connection, schema migration, `.env` loading |
| `seed.sql` | Starting database |

## Notes

- HEIC photos from an iPhone are converted with macOS `sips`, and the PDF uses the macOS Arial font, so those two parts expect macOS.
- `.env` and `qwe.db` are not in the repository.
