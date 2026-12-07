import pandas as pd

df = pd.read_csv("input/orders.csv")
df = df[df["status"] == "completed"].copy()
df["revenue"] = df["quantity"] * df["unit_price"]
out = (
    df.groupby("region", as_index=False)["revenue"]
    .sum()
    .rename(columns={"revenue": "total_revenue"})
)
out["total_revenue"] = out["total_revenue"].round(2)
out = out.sort_values("total_revenue", ascending=False).reset_index(drop=True)
out.to_csv("output/region_revenue.csv", index=False)
