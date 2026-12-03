BEGIN TRANSACTION;
CREATE TABLE addon ( addon_id INTEGER PRIMARY KEY, kind     TEXT NOT NULL CHECK (kind IN ('syrup', 'topping')), name     TEXT NOT NULL, price    REAL NOT NULL);
INSERT INTO "addon" VALUES(1,'syrup','Ваниль',250.0);
INSERT INTO "addon" VALUES(2,'syrup','Карамель',250.0);
INSERT INTO "addon" VALUES(3,'syrup','Лесной орех',250.0);
INSERT INTO "addon" VALUES(4,'syrup','Кокос',250.0);
INSERT INTO "addon" VALUES(5,'topping','Корица',100.0);
INSERT INTO "addon" VALUES(6,'topping','Какао',100.0);
INSERT INTO "addon" VALUES(7,'topping','Шоколадная крошка',150.0);
INSERT INTO "addon" VALUES(8,'topping','Кокосовая стружка',150.0);
CREATE TABLE addon_recipe ( addon_id      INTEGER NOT NULL REFERENCES addon(addon_id), ingredient_id INTEGER NOT NULL REFERENCES ingredient(ingredient_id), amount        REAL    NOT NULL CHECK (amount > 0), PRIMARY KEY (addon_id, ingredient_id));
INSERT INTO "addon_recipe" VALUES(2,11,20.0);
INSERT INTO "addon_recipe" VALUES(3,12,20.0);
INSERT INTO "addon_recipe" VALUES(4,13,20.0);
INSERT INTO "addon_recipe" VALUES(5,14,2.0);
INSERT INTO "addon_recipe" VALUES(6,8,3.0);
INSERT INTO "addon_recipe" VALUES(7,15,5.0);
INSERT INTO "addon_recipe" VALUES(8,16,5.0);
INSERT INTO "addon_recipe" VALUES(1,21,20.0);
CREATE TABLE barista (
    barista_id INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    hired_at   TEXT
);
INSERT INTO "barista" VALUES(1,'Ерлан','2025-11-01');
INSERT INTO "barista" VALUES(2,'Асем','2026-02-10');
INSERT INTO "barista" VALUES(3,'Бауыржан','2026-06-07');
INSERT INTO "barista" VALUES(4,'Айнур','2026-04-22');
INSERT INTO "barista" VALUES(5,'Нурсултан','2026-02-12');
INSERT INTO "barista" VALUES(6,'Мадина','2026-07-20');
INSERT INTO "barista" VALUES(7,'Ербол','2026-03-08');
INSERT INTO "barista" VALUES(8,'Сабина','2026-03-26');
CREATE TABLE customer (
    customer_id INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    email       TEXT UNIQUE,
    joined_at   TEXT
);
CREATE TABLE customer_phone (
    customer_id INTEGER REFERENCES customer(customer_id),
    phone_seq   INTEGER,
    phone       TEXT NOT NULL,
    label       TEXT,
    PRIMARY KEY (customer_id, phone_seq)
);
CREATE TABLE device ( token       TEXT PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customer(customer_id), created_at  TEXT NOT NULL);
CREATE TABLE ingredient ( ingredient_id INTEGER PRIMARY KEY, name          TEXT NOT NULL UNIQUE, unit          TEXT NOT NULL CHECK (unit IN ('мл', 'г', 'шт')), stock         REAL NOT NULL DEFAULT 0 CHECK (stock >= 0), low_level     REAL NOT NULL DEFAULT 0, shelf_days INTEGER, supplier_id INTEGER REFERENCES supplier(supplier_id), price REAL NOT NULL DEFAULT 0, pack REAL);
INSERT INTO "ingredient" VALUES(1,'Кофе в зёрнах','г',1901.0,300.0,NULL,3,12000.0,1000.0);
INSERT INTO "ingredient" VALUES(2,'Молоко','мл',5050.0,2000.0,7,1,650.0,1000.0);
INSERT INTO "ingredient" VALUES(3,'Сливки','мл',1600.0,500.0,10,1,2800.0,1000.0);
INSERT INTO "ingredient" VALUES(4,'Сахар','г',1810.0,300.0,NULL,3,450.0,1000.0);
INSERT INTO "ingredient" VALUES(5,'Чай чёрный','г',495.0,50.0,NULL,3,6000.0,100.0);
INSERT INTO "ingredient" VALUES(6,'Чай зелёный','г',500.0,50.0,NULL,3,7000.0,100.0);
INSERT INTO "ingredient" VALUES(7,'Матча','г',200.0,30.0,NULL,3,40000.0,100.0);
INSERT INTO "ingredient" VALUES(8,'Какао-порошок','г',556.0,150.0,NULL,3,5000.0,500.0);
INSERT INTO "ingredient" VALUES(9,'Стаканчик','шт',187.0,30.0,NULL,3,45.0,50.0);
INSERT INTO "ingredient" VALUES(11,'Сироп карамель','мл',880.0,150.0,NULL,3,4500.0,1000.0);
INSERT INTO "ingredient" VALUES(12,'Сироп лесной орех','мл',940.0,150.0,NULL,3,4500.0,1000.0);
INSERT INTO "ingredient" VALUES(13,'Сироп кокос','мл',1000.0,150.0,NULL,3,4500.0,1000.0);
INSERT INTO "ingredient" VALUES(14,'Корица','г',190.0,20.0,NULL,3,8000.0,100.0);
INSERT INTO "ingredient" VALUES(15,'Шоколадная крошка','г',495.0,50.0,NULL,3,6000.0,500.0);
INSERT INTO "ingredient" VALUES(16,'Кокосовая стружка','г',590.0,50.0,NULL,3,4000.0,500.0);
INSERT INTO "ingredient" VALUES(17,'Круассан','шт',7.0,5.0,2,2,350.0,1.0);
INSERT INTO "ingredient" VALUES(18,'Маффин','шт',20.0,5.0,3,2,300.0,1.0);
INSERT INTO "ingredient" VALUES(19,'Чизкейк','шт',10.0,3.0,4,2,650.0,1.0);
INSERT INTO "ingredient" VALUES(20,'Сэндвич','шт',8.0,3.0,2,2,750.0,1.0);
INSERT INTO "ingredient" VALUES(21,'Сироп ваниль','мл',3000.0,150.0,NULL,3,4500.0,1000.0);
INSERT INTO "ingredient" VALUES(22,'Молоко овсяное','мл',13390.0,1000.0,30,1,1900.0,1000.0);
INSERT INTO "ingredient" VALUES(23,'Молоко миндальное','мл',6000.0,1000.0,30,1,2300.0,1000.0);
INSERT INTO "ingredient" VALUES(24,'Молоко безлактозное','мл',6000.0,1000.0,30,1,900.0,1000.0);
CREATE TABLE login_qr ( token       TEXT PRIMARY KEY, created_at  TEXT NOT NULL, customer_id INTEGER REFERENCES customer(customer_id));
CREATE TABLE milk_option ( milk_id       INTEGER PRIMARY KEY, name          TEXT NOT NULL UNIQUE, price         REAL NOT NULL, ingredient_id INTEGER NOT NULL REFERENCES ingredient(ingredient_id));
INSERT INTO "milk_option" VALUES(1,'Овсяное',300.0,22);
INSERT INTO "milk_option" VALUES(2,'Миндальное',350.0,23);
INSERT INTO "milk_option" VALUES(3,'Безлактозное',200.0,24);
CREATE TABLE "order_item" ( item_id      INTEGER PRIMARY KEY, order_id     INTEGER NOT NULL REFERENCES orders(order_id), product_code TEXT    NOT NULL REFERENCES product(product_code), qty          INTEGER NOT NULL, unit_price   REAL    NOT NULL, sugar        INTEGER NOT NULL DEFAULT 0 CHECK (sugar BETWEEN 0 AND 3), syrup_id     INTEGER REFERENCES addon(addon_id), topping_id   INTEGER REFERENCES addon(addon_id), milk_id INTEGER REFERENCES milk_option(milk_id));
CREATE TABLE orders (
    order_id    INTEGER PRIMARY KEY,
    customer_id INTEGER REFERENCES customer(customer_id),
    barista_id  INTEGER REFERENCES barista(barista_id),
    created_at  TEXT
, report_id INTEGER REFERENCES report(report_id));
CREATE TABLE pos_sale ( external_id TEXT PRIMARY KEY, created_at  TEXT NOT NULL, items       TEXT NOT NULL);
CREATE TABLE product (
    product_code TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    price        REAL NOT NULL,
    size_ml      INTEGER
);
INSERT INTO "product" VALUES('LAT250','Латте',1200.0,250);
INSERT INTO "product" VALUES('AME200','Американо',900.0,200);
INSERT INTO "product" VALUES('CAP300','Капучино',1400.0,300);
INSERT INTO "product" VALUES('CRS001','Круассан',800.0,NULL);
INSERT INTO "product" VALUES('FLT200','Флэт уайт',1300.0,200);
INSERT INTO "product" VALUES('RAF300','Раф',1500.0,300);
INSERT INTO "product" VALUES('MOC300','Мокко',1500.0,300);
INSERT INTO "product" VALUES('ESP030','Эспрессо',700.0,30);
INSERT INTO "product" VALUES('TEA400','Чай чёрный',600.0,400);
INSERT INTO "product" VALUES('GRT400','Чай зелёный',600.0,400);
INSERT INTO "product" VALUES('MAT300','Матча латте',1600.0,300);
INSERT INTO "product" VALUES('COC300','Какао',1100.0,300);
INSERT INTO "product" VALUES('MFN001','Маффин',700.0,NULL);
INSERT INTO "product" VALUES('CHC001','Чизкейк',1300.0,NULL);
INSERT INTO "product" VALUES('SND001','Сэндвич',1600.0,NULL);
CREATE TABLE recipe ( product_code  TEXT    NOT NULL REFERENCES product(product_code), ingredient_id INTEGER NOT NULL REFERENCES ingredient(ingredient_id), amount        REAL    NOT NULL CHECK (amount > 0), PRIMARY KEY (product_code, ingredient_id));
INSERT INTO "recipe" VALUES('ESP030',1,9.0);
INSERT INTO "recipe" VALUES('ESP030',9,1.0);
INSERT INTO "recipe" VALUES('AME200',1,9.0);
INSERT INTO "recipe" VALUES('AME200',9,1.0);
INSERT INTO "recipe" VALUES('LAT250',1,9.0);
INSERT INTO "recipe" VALUES('LAT250',2,200.0);
INSERT INTO "recipe" VALUES('LAT250',9,1.0);
INSERT INTO "recipe" VALUES('CAP300',1,18.0);
INSERT INTO "recipe" VALUES('CAP300',2,240.0);
INSERT INTO "recipe" VALUES('CAP300',9,1.0);
INSERT INTO "recipe" VALUES('FLT200',1,18.0);
INSERT INTO "recipe" VALUES('FLT200',2,150.0);
INSERT INTO "recipe" VALUES('FLT200',9,1.0);
INSERT INTO "recipe" VALUES('RAF300',1,9.0);
INSERT INTO "recipe" VALUES('RAF300',3,200.0);
INSERT INTO "recipe" VALUES('RAF300',4,10.0);
INSERT INTO "recipe" VALUES('RAF300',9,1.0);
INSERT INTO "recipe" VALUES('MOC300',1,9.0);
INSERT INTO "recipe" VALUES('MOC300',2,220.0);
INSERT INTO "recipe" VALUES('MOC300',8,15.0);
INSERT INTO "recipe" VALUES('MOC300',9,1.0);
INSERT INTO "recipe" VALUES('TEA400',5,5.0);
INSERT INTO "recipe" VALUES('TEA400',9,1.0);
INSERT INTO "recipe" VALUES('GRT400',6,5.0);
INSERT INTO "recipe" VALUES('GRT400',9,1.0);
INSERT INTO "recipe" VALUES('MAT300',7,4.0);
INSERT INTO "recipe" VALUES('MAT300',2,250.0);
INSERT INTO "recipe" VALUES('MAT300',9,1.0);
INSERT INTO "recipe" VALUES('COC300',8,25.0);
INSERT INTO "recipe" VALUES('COC300',2,280.0);
INSERT INTO "recipe" VALUES('COC300',9,1.0);
INSERT INTO "recipe" VALUES('CRS001',17,1.0);
INSERT INTO "recipe" VALUES('MFN001',18,1.0);
INSERT INTO "recipe" VALUES('CHC001',19,1.0);
INSERT INTO "recipe" VALUES('SND001',20,1.0);
CREATE TABLE report ( report_id    INTEGER PRIMARY KEY, created_at   TEXT NOT NULL, orders_count INTEGER NOT NULL, revenue      REAL NOT NULL);
CREATE TABLE scan ( scan_id    INTEGER PRIMARY KEY, created_at TEXT NOT NULL, mode       TEXT NOT NULL CHECK (mode IN ('supply', 'count')), source     TEXT NOT NULL, image      TEXT, provider   TEXT, status     TEXT NOT NULL, result     TEXT);
CREATE TABLE scan_line ( line_id       INTEGER PRIMARY KEY, scan_id       INTEGER NOT NULL REFERENCES scan(scan_id), ingredient_id INTEGER REFERENCES ingredient(ingredient_id), qty           REAL NOT NULL, sure          INTEGER NOT NULL, expires       TEXT, seen          TEXT, expected REAL, photo INTEGER NOT NULL DEFAULT 1, resolved INTEGER NOT NULL DEFAULT 0, seen_en TEXT);
CREATE TABLE stock_lot ( lot_id        INTEGER PRIMARY KEY, ingredient_id INTEGER NOT NULL REFERENCES ingredient(ingredient_id), qty_left      REAL    NOT NULL CHECK (qty_left >= 0), expires_at    TEXT    NOT NULL, created_at    TEXT    NOT NULL, scan_id       INTEGER REFERENCES scan(scan_id));
INSERT INTO "stock_lot" VALUES(1,2,0.0,'2026-11-28','2026-11-21 15:54:25',NULL);
INSERT INTO "stock_lot" VALUES(2,22,7390.0,'2026-12-21','2026-11-21 16:03:29',NULL);
INSERT INTO "stock_lot" VALUES(3,22,6000.0,'2026-12-21','2026-11-21 16:40:04',NULL);
INSERT INTO "stock_lot" VALUES(4,24,0.0,'2027-05-11','2026-11-22 17:11:08',NULL);
INSERT INTO "stock_lot" VALUES(5,23,0.0,'2027-04-28','2026-11-22 17:11:08',NULL);
INSERT INTO "stock_lot" VALUES(6,24,6000.0,'2027-05-11','2026-12-03 13:01:25',NULL);
INSERT INTO "stock_lot" VALUES(7,23,6000.0,'2027-04-28','2026-12-03 13:01:25',NULL);
CREATE TABLE stock_move ( move_id       INTEGER PRIMARY KEY, ingredient_id INTEGER NOT NULL REFERENCES ingredient(ingredient_id), amount        REAL    NOT NULL, created_at    TEXT    NOT NULL, order_id      INTEGER REFERENCES orders(order_id), note          TEXT, scan_id INTEGER REFERENCES scan(scan_id));
CREATE TABLE supplier ( supplier_id INTEGER PRIMARY KEY, name        TEXT NOT NULL UNIQUE, km          REAL NOT NULL, days        TEXT NOT NULL);
INSERT INTO "supplier" VALUES(1,'Молочная ферма',24.0,'0,2,4');
INSERT INTO "supplier" VALUES(2,'Пекарня',7.0,'0,1,2,3,4,5');
INSERT INTO "supplier" VALUES(3,'Кофе и бакалея',16.0,'0');
COMMIT;
