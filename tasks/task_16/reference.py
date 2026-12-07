import pandas as pd

df = pd.read_json("input/metrics.json")
out = df[(df["latency_ms"] > 200) | (df["status_code"] >= 500)]
out = out.sort_values("latency_ms", ascending=False).head(5)
out.to_csv("output/slow_or_failed.csv", index=False)
