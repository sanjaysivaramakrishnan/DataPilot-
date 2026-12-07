import pandas as pd

df = pd.read_json("input/products.json")
df["category"] = df["category"].fillna("Uncategorized").replace({"unknown": "Uncategorized", "": "Uncategorized"})
df = df[df["stock"] >= 0].copy()
df = df.sort_values("updated_at").drop_duplicates(subset=["sku"], keep="last")
df = df.sort_values("sku").reset_index(drop=True)
df.to_csv("output/clean_products.csv", index=False)
