"""Deterministic synthetic dataset for the ERPNext vs Odoo Community evaluation.

No real PARIS data. Every name is prefixed TEST. Running it twice gives identical files.
Outputs CSV files plus expected.json (numbers each system must reproduce).
"""
import csv
import json
import pathlib

OUT = pathlib.Path(__file__).parent / "out"
OUT.mkdir(exist_ok=True)

COMPANY = "TEST PARIS GROUP"
ACTIVITIES = ["RETAIL", "WHOLESALE"]
BRANCHES = [  # code, activity
    ("TEST-BR1", "RETAIL"), ("TEST-BR2", "RETAIL"), ("TEST-BR3", "RETAIL"),
    ("TEST-BR4", "WHOLESALE"), ("TEST-BR5", "WHOLESALE"),
]
WAREHOUSES = ["TEST-WH-MAIN"] + [f"TEST-WH-{b[0][-3:]}" for b in BRANCHES]
USERS = [
    ("test.owner", "owner", "ALL"), ("test.mgr.retail", "activity_manager", "RETAIL"),
    ("test.mgr.wholesale", "activity_manager", "WHOLESALE"), ("test.mgr.branches", "branches_manager", "ALL"),
    ("test.mgr.br1", "branch_manager", "TEST-BR1"), ("test.cashier.br1", "cashier", "TEST-BR1"),
    ("test.stock.br1", "stock_user", "TEST-BR1"), ("test.accountant", "accountant", "ALL"),
]
COLORS = ["BLK", "WHT", "NVY", "RED", "BEG"]
SIZES = ["S", "M", "L", "XL", "2XL", "3XL"]
SEASONS = ["SUMMER", "WINTER"]
PAYMENTS = ["CASH", "CARD", "WALLET"]


def write(name, header, rows):
    with open(OUT / name, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    return len(rows)


models, variants, stock = [], [], []
for m in range(1, 11):
    code = f"TEST-M{m:02d}"
    cost = 100 + 10 * m                 # 110 .. 200
    retail = cost * 2                   # 220 .. 400
    wholesale = int(cost * 1.5)         # 165 .. 300
    season = SEASONS[m % 2]
    models.append((code, f"TEST Model {m:02d}", season, cost, retail, wholesale))
    for ci, c in enumerate(COLORS):
        for si, s in enumerate(SIZES):
            sku = f"{code}-{c}-{s}"
            barcode = f"29{m:02d}{ci:02d}{si:02d}{(m * 7 + ci * 3 + si) % 100000:05d}"
            variants.append((sku, code, c, s, barcode, cost, retail, wholesale))
            for wi, wh in enumerate(WAREHOUSES):
                # main warehouse 20; branches 4; model 10 is dead stock only in main; 3XL of model 1 is zero in BR1
                qty = 20 if wi == 0 else 4
                if m == 10 and wi != 0:
                    qty = 0
                if m == 1 and s == "3XL" and wh == "TEST-WH-BR1":
                    qty = 0
                stock.append((wh, sku, qty, cost))

customers = [(f"TEST-CUST-{i:02d}", f"TEST Wholesale Customer {i:02d}", 5000 * i) for i in range(1, 11)]
suppliers = [(f"TEST-SUP-{i}", f"TEST Supplier {i}") for i in range(1, 6)]
supplier_prices = []
for m_code, _, _, cost, _, _ in models:
    n = int(m_code[-2:])
    a, b = suppliers[n % 5][0], suppliers[(n + 1) % 5][0]
    supplier_prices += [(m_code, a, cost), (m_code, b, cost + 5)]
price_lists = []
for sku, _, _, _, _, cost, retail, wholesale in variants:
    price_lists += [("RETAIL", sku, 1, retail), ("WHOLESALE", sku, 1, wholesale),
                    ("WHOLESALE-QTY", sku, 12, int(wholesale * 0.95))]

counts = {
    "branches.csv": write("branches.csv", ["branch", "activity"], BRANCHES),
    "warehouses.csv": write("warehouses.csv", ["warehouse"], [(w,) for w in WAREHOUSES]),
    "users.csv": write("users.csv", ["login", "role", "scope"], USERS),
    "models.csv": write("models.csv", ["model", "name", "season", "cost", "retail", "wholesale"], models),
    "variants.csv": write("variants.csv", ["sku", "model", "color", "size", "barcode", "cost", "retail", "wholesale"], variants),
    "opening_stock.csv": write("opening_stock.csv", ["warehouse", "sku", "qty", "unit_cost"], stock),
    "customers.csv": write("customers.csv", ["code", "name", "credit_limit"], customers),
    "suppliers.csv": write("suppliers.csv", ["code", "name"], suppliers),
    "supplier_prices.csv": write("supplier_prices.csv", ["model", "supplier", "price"], supplier_prices),
    "price_lists.csv": write("price_lists.csv", ["list", "sku", "min_qty", "price"], price_lists),
}

# Expected numbers for cashier scenario K1 at TEST-BR1 (prices are final, no tax in this dataset)
v = {r[0]: r for r in variants}
k12 = ["TEST-M01-BLK-M", "TEST-M02-WHT-L", "TEST-M03-NVY-S"]          # K1.2: 3 pieces, cash
k12_total = sum(v[s][6] for s in k12)
k12_cogs = sum(v[s][5] for s in k12)
k14 = ["TEST-M04-RED-M", "TEST-M04-RED-L"]                              # K1.4: 10% discount, split payment
k14_gross = sum(v[s][6] for s in k14)
k14_net = k14_gross * 90 // 100
k16_refund = v["TEST-M02-WHT-L"][6]                                     # K1.6: return one piece from K1.2
opening_cash, counted_short = 500, 20                                   # K1.9: cash counted 20 short
cash_sales = k12_total + 300                                            # K1.4 pays 300 cash, rest card
expected = {
    "company": COMPANY, "activities": ACTIVITIES, "payments": PAYMENTS, "file_rows": counts,
    "barcodes_unique": len({r[4] for r in variants}) == len(variants),
    "opening_stock_units": sum(r[2] for r in stock),
    "opening_stock_value": sum(r[2] * r[3] for r in stock),
    "K1.2": {"skus": k12, "total": k12_total, "cogs": k12_cogs, "stock_delta_each": -1},
    "K1.4": {"skus": k14, "gross": k14_gross, "discount_pct": 10, "net": k14_net,
             "cash_part": 300, "card_part": k14_net - 300},
    "K1.6": {"sku": "TEST-M02-WHT-L", "refund": k16_refund, "stock_delta": 1},
    "K1.7": {"sku": "TEST-M01-BLK-3XL", "warehouse": "TEST-WH-BR1", "on_hand": 0, "must_not_go_negative_silently": True},
    "K1.9": {"opening_cash": opening_cash, "expected_cash": opening_cash + cash_sales - k16_refund,
             "counted_cash": opening_cash + cash_sales - k16_refund - counted_short, "difference": -counted_short},
    "session_net_sales": k12_total + k14_net - k16_refund,
}
(OUT / "expected.json").write_text(json.dumps(expected, indent=2, ensure_ascii=False), encoding="utf-8")
print(json.dumps(expected, indent=2, ensure_ascii=False))
