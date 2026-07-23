import pandas as pd
import re

df = pd.read_excel("C:/Users/AD/Downloads/app/Video Performance List_20260112070330.xlsx", header=0)
header_col_0 = df.columns[0]

print("Header gốc:", header_col_0)
match = re.search(r"\d{4}-\d{2}-\d{2}\s~\s\d{4}-\d{2}-\d{2}", header_col_0)

if match:
    date_range = match.group()
    print("Date Range:", date_range)
else:
    print("Không tìm thấy Date Range")
