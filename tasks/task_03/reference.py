import pandas as pd

df = pd.read_csv("input/invoices.csv")
cleaned_amt = df["amount"].astype(str).str.replace("$", "", regex=False).str.replace(",", "", regex=False)
df["amount"] = pd.to_numeric(cleaned_amt, errors="coerce")
df = df.dropna(subset=["amount"]).copy()

parsed_dates = pd.to_datetime(df["invoice_date"], format="mixed", dayfirst=False)
df["invoice_date"] = parsed_dates.dt.strftime("%Y-%m-%d")

df = df[df["amount"] >= 1000].sort_values("invoice_date", ascending=True).reset_index(drop=True)
df.to_csv("output/valid_invoices.csv", index=False)
