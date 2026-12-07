import pandas as pd

df = pd.read_csv("input/sales.csv")
df["region"] = df["region"].str.strip()
df = df.drop_duplicates()
df = df.dropna(subset=["amount"])
df.to_csv("output/cleaned_sales.csv", index=False)
