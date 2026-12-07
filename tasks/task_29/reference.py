from html.parser import HTMLParser
import pandas as pd

class ProductsTableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_target = False
        self.in_cell = False
        self.rows = []
        self.cur_row = []
        self.cur_text = []

    def handle_starttag(self, tag, attrs):
        attr_map = dict(attrs)
        if tag == "table" and attr_map.get("id") == "products":
            self.in_target = True
        elif self.in_target and tag == "tr":
            self.cur_row = []
        elif self.in_target and tag in ("th", "td"):
            self.in_cell = True
            self.cur_text = []

    def handle_endtag(self, tag):
        if tag == "table" and self.in_target:
            self.in_target = False
        elif self.in_target and tag in ("th", "td") and self.in_cell:
            self.cur_row.append("".join(self.cur_text).strip())
            self.in_cell = False
        elif self.in_target and tag == "tr" and self.cur_row:
            self.rows.append(self.cur_row)

    def handle_data(self, data):
        if self.in_cell:
            self.cur_text.append(data)

with open("input/catalog.html", "r", encoding="utf-8") as f:
    html = f.read()

parser = ProductsTableParser()
parser.feed(html)
df = pd.DataFrame(parser.rows[1:], columns=parser.rows[0])
df["price"] = df["price"].astype(float)
df.to_csv("output/product_catalog.csv", index=False)
