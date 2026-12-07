import pandas as pd

df = pd.read_csv("input/customers.csv")
df["name"] = df["name"].astype(str).str.strip()
df["email"] = df["email"].fillna("").astype(str).str.strip().str.lower()
df = df[df["email"].str.contains("@", regex=False)]
df = df.drop_duplicates(subset=["email"], keep="first")
df.to_csv("output/clean_customers.csv", index=False)
