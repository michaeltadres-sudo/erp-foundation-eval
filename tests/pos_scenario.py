"""One cashier scenario, identical for every system. Prices are tax-free retail prices from the dataset.

POS_WH / POS_NO_STOCK let the same scenario run a second time on another branch of the same site.
"""
import os

BRANCH_WH = os.environ.get("POS_WH", "TEST-WH-BR1")
OPENING_CASH = 500
QUICK = ["TEST-M01-BLK-M", "TEST-M02-WHT-L", "TEST-M03-NVY-S"]        # K1.2 barcode sale, cash 720
MIXED = ["TEST-M06-BLK-S", "TEST-M06-RED-L", "TEST-M06-WHT-XL"]        # K1.3 one model, 3 colours/sizes, card 960
DISC = ["TEST-M04-RED-M", "TEST-M04-RED-L"]                              # K1.4 10% discount, cash 300 + card 204
PARTIAL_RETURN = "TEST-M02-WHT-L"                                        # K1.6 one piece of the quick sale, cash -240
NO_STOCK = os.environ.get("POS_NO_STOCK", "TEST-M01-BLK-3XL")                                            # K1.7 on-hand is 0 in this branch
CANCEL = "TEST-M07-BLK-M"                                                # unpaid order that gets cancelled
PRICE = {"TEST-M01": 220, "TEST-M02": 240, "TEST-M03": 260, "TEST-M04": 280, "TEST-M06": 320, "TEST-M07": 340, "TEST-M10": 400}
COUNTED_SHORT = 20
price = lambda sku: PRICE[sku[:8]]
QUICK_TOTAL = sum(price(s) for s in QUICK)                 # 720
MIXED_TOTAL = sum(price(s) for s in MIXED)                 # 960
DISC_NET = sum(price(s) for s in DISC) * 90 // 100         # 504
EXPECTED_CASH = OPENING_CASH + QUICK_TOTAL + 300 - price(PARTIAL_RETURN)   # 1280
NET_SALES = QUICK_TOTAL + MIXED_TOTAL + DISC_NET - price(PARTIAL_RETURN) - MIXED_TOTAL   # 984, before the no-stock attempt
FINAL_STOCK_DELTA = {"TEST-M01-BLK-M": -1, "TEST-M02-WHT-L": 0, "TEST-M03-NVY-S": -1, "TEST-M06-BLK-S": 0,
                     "TEST-M06-RED-L": 0, "TEST-M06-WHT-XL": 0, "TEST-M04-RED-M": -1, "TEST-M04-RED-L": -1, "TEST-M07-BLK-M": 0}
