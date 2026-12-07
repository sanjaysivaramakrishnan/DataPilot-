import pandas as pd

df = pd.read_excel("input/ledger.xlsx", sheet_name="Transactions")
df["tx_date"] = pd.to_datetime(df["tx_date"], format="mixed").dt.strftime("%Y-%m-%d")
df["amount_dollars"] = (df["amount_cents"] / 100.0).round(2)
df = df.drop(columns=["amount_cents"])
df.to_excel("output/ledger_fixed.xlsx", index=False)
