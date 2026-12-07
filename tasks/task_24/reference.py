import pandas as pd

items = pd.read_csv("input/items.csv")
prices = pd.read_json("input/prices.json")
out = items.merge(prices, on="sku", how="inner")
out["line_total"] = (out["qty"] * out["unit_price"]).round(2)
out = out[["item_id", "sku", "qty", "unit_price", "line_total"]].sort_values("item_id")
out.to_csv("output/priced_items.csv", index=False)
