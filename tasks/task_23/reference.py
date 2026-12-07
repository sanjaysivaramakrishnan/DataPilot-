import pandas as pd

jan = pd.read_csv("input/jan_sales.csv")
feb = pd.read_csv("input/feb_sales.csv")
out = pd.concat([jan, feb], ignore_index=True).drop_duplicates(subset=["sale_id"], keep="last")
out = out.sort_values("sale_id")
out.to_csv("output/q1_partial_sales.csv", index=False)
