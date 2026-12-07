import pandas as pd

accounts = pd.read_excel("input/workbook.xlsx", sheet_name="Accounts")
invoices = pd.read_excel("input/workbook.xlsx", sheet_name="Invoices")
merged = accounts.merge(invoices, on="account_id", how="left")
merged["amount"] = merged["amount"].fillna(0.0)
out = (
    merged.groupby("account_name", as_index=False)["amount"]
    .sum()
    .rename(columns={"amount": "total_amount"})
)
out["total_amount"] = out["total_amount"].round(2)
out = out.sort_values("account_name")
out.to_csv("output/account_totals.csv", index=False)
