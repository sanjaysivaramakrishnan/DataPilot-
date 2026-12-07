import pandas as pd

df = pd.read_csv("input/tickets.csv")
out = df[(df["priority"] == "High") & (df["status"] != "Closed")].sort_values(
    ["created_date", "ticket_id"], ascending=[True, True]
)
out.to_csv("output/open_high_tickets.csv", index=False)
