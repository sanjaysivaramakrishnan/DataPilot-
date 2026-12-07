import pandas as pd

df = pd.read_csv("input/sales_quarterly.csv")
piv = df.pivot_table(index="product", columns="quarter", values="revenue", aggfunc="sum", fill_value=0.0)
for q in ["Q1", "Q2", "Q3", "Q4"]:
    if q not in piv.columns:
        piv[q] = 0.0
piv = piv[["Q1", "Q2", "Q3", "Q4"]]
piv["annual_total"] = piv.sum(axis=1)
out = piv.reset_index().sort_values("product")
out.to_csv("output/product_quarters.csv", index=False)
