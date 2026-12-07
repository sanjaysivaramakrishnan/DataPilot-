import json
import pandas as pd

with open("input/company.json", "r", encoding="utf-8") as f:
    data = json.load(f)

rows = []
for dept in data["departments"]:
    for emp in dept["employees"]:
        rows.append(
            {
                "department": dept["name"],
                "emp_id": emp["emp_id"],
                "name": emp["name"],
                "role": emp["role"],
            }
        )

df = pd.DataFrame(rows).sort_values("emp_id")
df.to_excel("output/employees_flat.xlsx", index=False)
