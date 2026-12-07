import pandas as pd

orders = pd.read_csv("input/orders.csv")
customers = pd.read_csv("input/customers.csv")
merged = orders.merge(customers, on="customer_id", how="inner")
out = merged[["order_id", "customer_name", "tier", "amount"]].sort_values("order_id")
out.to_csv("output/order_customers.csv", index=False)
