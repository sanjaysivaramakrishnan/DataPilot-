import pandas as pd

emp = pd.read_csv("input/employees.csv")
dept = pd.read_csv("input/departments.csv")
merged = emp.merge(dept, on="dept_id", how="left")
merged["dept_name"] = merged["dept_name"].fillna("Unassigned")
out = merged[["emp_id", "name", "dept_name"]].sort_values("emp_id")
out.to_csv("output/emp_with_dept.csv", index=False)
