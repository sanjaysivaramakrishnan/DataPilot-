import pandas as pd

df = pd.read_csv("input/users.csv")
dt = pd.to_datetime(df["signup_date"])
df["signup_year"] = dt.dt.year.astype(int)
df["signup_month"] = dt.dt.month.astype(int)
mapping = {"yes": True, "1": True, "true": True, "no": False, "0": False, "false": False}
df["is_active"] = df["is_active"].astype(str).str.strip().str.lower().map(mapping)
df.to_csv("output/users_typed.csv", index=False)
