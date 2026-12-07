import pandas as pd

df = pd.read_csv("input/events.csv")
ts = pd.to_datetime(df["event_ts"])
df["event_date"] = ts.dt.strftime("%Y-%m-%d")
df["event_hour"] = ts.dt.hour.astype(int)
df["duration_ms"] = df["duration_ms"].astype(str).str.replace("ms", "", regex=False).str.strip().astype(int)
df.to_csv("output/events_parsed.csv", index=False)
