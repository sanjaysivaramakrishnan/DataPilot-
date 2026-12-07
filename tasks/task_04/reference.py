import pandas as pd

df = pd.read_csv("input/orders_dirty.csv")
df["status"] = df["status"].astype(str).str.strip().str.lower()
df["discount"] = df["discount"].fillna(0.0)
df = df.drop(columns=["notes"])
df.to_csv("output/clean_orders.csv", index=False)
