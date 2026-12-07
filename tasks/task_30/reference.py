from html.parser import HTMLParser
import pandas as pd

class TableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_cell = False
        self.rows = []
        self.cur_row = []
        self.cur_text = []

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.cur_row = []
        elif tag in ("th", "td"):
            self.in_cell = True
            self.cur_text = []

    def handle_endtag(self, tag):
        if tag in ("th", "td") and self.in_cell:
            self.cur_row.append("".join(self.cur_text).strip())
            self.in_cell = False
        elif tag == "tr" and self.cur_row:
            self.rows.append(self.cur_row)

    def handle_data(self, data):
        if self.in_cell:
            self.cur_text.append(data)

with open("input/pricing.html", "r", encoding="utf-8") as f:
    html = f.read()

parser = TableParser()
parser.feed(html)
df = pd.DataFrame(parser.rows[1:], columns=parser.rows[0])
df["users"] = df["users"].str.replace(",", "", regex=False).astype(int)
df["monthly_price"] = df["monthly_price"].str.replace("$", "", regex=False).str.replace(",", "", regex=False).astype(float)
df.to_excel("output/pricing_clean.xlsx", index=False)
