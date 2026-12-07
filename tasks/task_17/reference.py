import pandas as pd

df = pd.read_csv("input/transactions.csv")
out = (
    df.groupby("category", as_index=False)
    .agg(
        tx_count=("tx_id", "count"),
        total_amount=("amount", "sum"),
        avg_amount=("amount", "mean"),
    )
)
out["total_amount"] = out["total_amount"].round(2)
out["avg_amount"] = out["avg_amount"].round(2)
out = out.sort_values("total_amount", ascending=False)
out.to_csv("output/category_summary.csv", index=False)
