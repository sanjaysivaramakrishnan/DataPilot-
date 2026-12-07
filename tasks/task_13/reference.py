import pandas as pd

df = pd.read_csv("input/employees.csv")
out = df[df["department"].isin(["Engineering", "Data"]) & (df["tenure_years"] >= 2)]
out = out[["emp_id", "name", "department", "salary"]].sort_values("salary", ascending=False)
out.to_csv("output/senior_tech.csv", index=False)
