import pandas as pd

df = pd.read_csv("input/projects.csv")
s = pd.to_datetime(df["start_date"])
e = pd.to_datetime(df["end_date"])
df["duration_days"] = (e - s).dt.days.astype(int)

def parse_budget(val):
    text = str(val).strip().lower()
    if text.endswith("k"):
        return float(text[:-1]) * 1000.0
    return float(text)

df["budget"] = df["budget"].apply(parse_budget)
df.to_csv("output/projects_typed.csv", index=False)
