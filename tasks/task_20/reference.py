import pandas as pd

df = pd.read_csv("input/support_logs.csv")
out = (
    df.groupby("agent_id", as_index=False)
    .agg(
        ticket_count=("ticket_id", "count"),
        resolved_count=("resolved", "sum"),
    )
)
out["resolved_count"] = out["resolved_count"].astype(int)
out["resolution_rate_pct"] = (out["resolved_count"] / out["ticket_count"] * 100.0).round(1)
out = out.sort_values(["resolution_rate_pct", "agent_id"], ascending=[False, True])
out.to_csv("output/agent_kpis.csv", index=False)
