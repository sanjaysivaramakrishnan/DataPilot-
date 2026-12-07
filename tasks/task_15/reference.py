import pandas as pd

df = pd.read_csv("input/shipments.csv")
mask = (
    (df["delivered_date"] >= "2026-02-01")
    & (df["delivered_date"] <= "2026-02-28")
    & (df["weight_kg"] > 5.0)
)
out = df[mask].sort_values(["delivered_date", "shipment_id"], ascending=[True, True])
out.to_csv("output/feb_heavy_shipments.csv", index=False)
