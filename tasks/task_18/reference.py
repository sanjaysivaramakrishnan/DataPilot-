import pandas as pd

df = pd.read_csv("input/attendance.csv")
out = (
    df.groupby(["department", "month"], as_index=False)
    .agg(
        avg_hours=("hours", "mean"),
        total_overtime=("overtime_hours", "sum"),
    )
)
out["avg_hours"] = out["avg_hours"].round(2)
out["total_overtime"] = out["total_overtime"].round(2)
out = out.sort_values(["department", "month"], ascending=[True, True])
out.to_csv("output/dept_monthly.csv", index=False)
