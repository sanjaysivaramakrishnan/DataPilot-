import pandas as pd

df = pd.read_csv("input/inventory.csv")
out = df[(df["stock"] <= df["reorder_level"]) & (~df["discontinued"])].copy()
out["units_needed"] = out["reorder_level"] * 2 - out["stock"]
out = out.sort_values("units_needed", ascending=False)
out.to_csv("output/reorder_list.csv", index=False)
