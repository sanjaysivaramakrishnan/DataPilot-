import pandas as pd

df = pd.read_excel("input/expenses.xlsx", sheet_name="Expenses")
df = df.dropna(how="all").copy()
df["department"] = df["department"].ffill()
df["cost"] = df["cost"].astype(str).str.replace("USD ", "", regex=False).astype(float)
df.to_csv("output/clean_expenses.csv", index=False)
