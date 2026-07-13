import pandas as pd
import re

def clean_number(x):
    if pd.isna(x):
        return 0.0
    s = str(x).replace(",", "").replace("%", "")
    try:
        return float(s)
    except:
        return 0.0
    
def clean_percent(val):
    if val is None:
        return None
    if isinstance(val, str):
        val = val.replace("%", "").strip()
    try:
        return float(val) / 100
    except:
        return None

def extract_date_range_from_file(file_obj, is_csv):
    if is_csv:
        header_df = pd.read_csv(file_obj, nrows=0)
    else:
        header_df = pd.read_excel(file_obj, nrows=0)

    header_col_0 = header_df.columns[0]
    match = re.search(r"\d{4}-\d{2}-\d{2}\s~\s\d{4}-\d{2}-\d{2}", header_col_0)
    return match.group() if match else None
