import os
from datetime import datetime
import numpy as np
import pdfplumber
import pandas as pd
import re

RESULT_DIR = "results"
os.makedirs(RESULT_DIR, exist_ok=True)
TICKER_DTYPE = {"Kode Efek": str, "SHARE_CODE": str}
ONE_PERCENT_META_COLS = [
    "ISSUER_NAME",
    "INVESTOR_CLASSIFICATION",
    "CONTROLLER_OR_AFFILIATE",
    "LOCAL_FOREIGN",
    "NATIONALITY",
    "DOMICILE",
]
ONE_PERCENT_NUM_COLS = [
    "HOLDINGS_SCRIPLESS",
    "HOLDINGS_SCRIP",
    "TOTAL_HOLDING_SHARES",
    "PERCENTAGE",
]


def _read_cached_csv(csv_path: str) -> pd.DataFrame:
    return pd.read_csv(csv_path, dtype=TICKER_DTYPE)


def _extract_one_percent_date_label(df: pd.DataFrame, excel_path: str) -> str:
    if "DATE" in df.columns:
        parsed_dates = pd.to_datetime(df["DATE"], errors="coerce").dropna()
        if not parsed_dates.empty:
            return parsed_dates.iloc[0].strftime("%d-%b-%Y").upper()

    basename = os.path.basename(excel_path)
    m = re.match(r"^(\d{8})_", basename)
    if m:
        try:
            return datetime.strptime(m.group(1), "%Y%m%d").strftime("%d-%b-%Y").upper()
        except ValueError:
            pass
    return "Date"


def _load_one_percent_snapshot(excel_path: str) -> tuple[pd.DataFrame, str]:
    """Read and normalize a single monthly 1% shareholder Excel report."""
    df_raw = pd.read_excel(excel_path, header=None)

    header_idx = -1
    for idx, row in df_raw.iterrows():
        row_str = " ".join(str(x) for x in row if pd.notna(x)).upper()
        if "SHARE_CODE" in row_str and "ISSUER_NAME" in row_str:
            header_idx = idx
            break

    if header_idx == -1:
        raise ValueError(f"Could not find 1% header row in Excel: {os.path.basename(excel_path)}")

    raw_header = [
        str(c).strip() if pd.notna(c) else f"Col_{i}"
        for i, c in enumerate(df_raw.iloc[header_idx].tolist())
    ]

    df = df_raw.iloc[header_idx + 1:].copy()
    df.columns = raw_header

    # Older 1% files (Feb-Mar 2026) used INVESTOR_TYPE instead of INVESTOR_CLASSIFICATION.
    if "INVESTOR_TYPE" in df.columns and "INVESTOR_CLASSIFICATION" not in df.columns:
        df = df.rename(columns={"INVESTOR_TYPE": "INVESTOR_CLASSIFICATION"})

    if "SHARE_CODE" in df.columns:
        # Excel may store ticker 'TRUE' as boolean True; restore uppercase 4-char string.
        df["SHARE_CODE"] = (
            df["SHARE_CODE"]
            .where(df["SHARE_CODE"].notna(), "")
            .astype(str)
            .str.strip()
            .str.upper()
        )
        df = df[df["SHARE_CODE"].str.match(r"^[A-Z0-9]{4}$", na=False)].copy()

    date_label = _extract_one_percent_date_label(df, excel_path)

    for col in ["ISSUER_NAME", "INVESTOR_NAME"] + ONE_PERCENT_META_COLS[1:]:
        if col in df.columns:
            series = df[col].where(df[col].notna(), np.nan)
            mask = series.notna()
            cleaned = series.loc[mask].astype(str).str.strip()
            cleaned = cleaned.replace({"None": np.nan, "none": np.nan, "": np.nan, "nan": np.nan, "NaN": np.nan})
            df[col] = np.nan
            df[col] = df[col].astype(object)
            df.loc[mask, col] = cleaned

    if "INVESTOR_NAME" in df.columns:
        df = df[df["INVESTOR_NAME"].notna()].copy()

    for col in ONE_PERCENT_NUM_COLS:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0)
        else:
            df[col] = 0

    for col in ONE_PERCENT_META_COLS:
        if col not in df.columns:
            df[col] = np.nan

    # Aggregate in case a shareholder appears in both scrip and scripless accounts.
    agg_spec = {col: "first" for col in ONE_PERCENT_META_COLS}
    for col in ONE_PERCENT_NUM_COLS:
        agg_spec[col] = "sum"

    df_agg = df.groupby(["SHARE_CODE", "INVESTOR_NAME"], as_index=False).agg(agg_spec)
    return df_agg, date_label


def parse_one_percent_excel(
    excel_path: str,
    previous_excel_path: str | None = None,
    log_callback=None,
) -> pd.DataFrame:
    """
    Parse a monthly IDX >1% shareholder Excel file and compute month-over-month
    share changes against the previous month's report when available.
    """
    excel_filename = os.path.basename(excel_path)
    stem = os.path.splitext(excel_filename)[0]
    csv_filename = f"{stem}_diff.csv" if previous_excel_path else f"{stem}.csv"
    csv_path = os.path.join(RESULT_DIR, csv_filename)

    if os.path.exists(csv_path):
        if log_callback:
            log_callback(f"CSV already exists, loading from {csv_path}")
        print(f"CSV already exists, loading from {csv_path}")
        return _read_cached_csv(csv_path)

    if log_callback:
        log_callback(f"Parsing 1% Excel file: {excel_filename}...")
    print(f"Parsing 1% Excel file: {excel_filename}...")

    curr_df, curr_date = _load_one_percent_snapshot(excel_path)

    if not previous_excel_path or not os.path.exists(previous_excel_path):
        df_out = curr_df.copy()
        df_out["Perubahan"] = 0
        df_out = df_out.sort_values(
            ["SHARE_CODE", "TOTAL_HOLDING_SHARES", "INVESTOR_NAME"],
            ascending=[True, False, True],
        ).reset_index(drop=True)
        df_out.insert(0, "No", range(1, len(df_out) + 1))

        if not df_out.empty:
            df_out.to_csv(csv_path, index=False)
        if log_callback:
            log_callback(f"Done. No previous month found; loaded {len(df_out)} rows.")
        print(f"Parsed 1% snapshot and saved CSV to {csv_path}")
        return df_out

    if log_callback:
        log_callback(f"Comparing with previous month: {os.path.basename(previous_excel_path)}...")
    prev_df, prev_date = _load_one_percent_snapshot(previous_excel_path)
    if prev_date == curr_date:
        prev_date = f"{prev_date} (Prev)"

    merged = pd.merge(
        curr_df,
        prev_df,
        on=["SHARE_CODE", "INVESTOR_NAME"],
        how="outer",
        suffixes=("_curr", "_prev"),
    )

    out_data = {
        "SHARE_CODE": merged["SHARE_CODE"],
        "ISSUER_NAME": merged["ISSUER_NAME_curr"].combine_first(merged["ISSUER_NAME_prev"]),
        "INVESTOR_NAME": merged["INVESTOR_NAME"],
    }
    for col in ONE_PERCENT_META_COLS[1:]:
        out_data[col] = merged[f"{col}_curr"].combine_first(merged[f"{col}_prev"])

    prev_shares = pd.to_numeric(merged["TOTAL_HOLDING_SHARES_prev"], errors="coerce").fillna(0).astype("int64")
    curr_shares = pd.to_numeric(merged["TOTAL_HOLDING_SHARES_curr"], errors="coerce").fillna(0).astype("int64")
    prev_pct = pd.to_numeric(merged["PERCENTAGE_prev"], errors="coerce").fillna(0.0).round(2)
    curr_pct = pd.to_numeric(merged["PERCENTAGE_curr"], errors="coerce").fillna(0.0).round(2)
    curr_scripless = pd.to_numeric(merged["HOLDINGS_SCRIPLESS_curr"], errors="coerce").fillna(0).astype("int64")
    curr_scrip = pd.to_numeric(merged["HOLDINGS_SCRIP_curr"], errors="coerce").fillna(0).astype("int64")

    out_data[f"HOLDINGS_SCRIPLESS ({curr_date})"] = curr_scripless
    out_data[f"HOLDINGS_SCRIP ({curr_date})"] = curr_scrip
    out_data[f"Total Shares ({prev_date})"] = prev_shares
    out_data[f"Percentage ({prev_date})"] = prev_pct
    out_data[f"Total Shares ({curr_date})"] = curr_shares
    out_data[f"Percentage ({curr_date})"] = curr_pct
    out_data["Perubahan"] = curr_shares - prev_shares
    out_data["Perubahan (%)"] = (curr_pct - prev_pct).round(2)

    df_diff = pd.DataFrame(out_data)
    # Drop optional metadata column if completely empty across both months (e.g. pre-Oct 2026).
    if "CONTROLLER_OR_AFFILIATE" in df_diff.columns and df_diff["CONTROLLER_OR_AFFILIATE"].isna().all():
        df_diff = df_diff.drop(columns=["CONTROLLER_OR_AFFILIATE"])

    df_changes = df_diff[df_diff["Perubahan"] != 0].copy()
    df_changes = df_changes.sort_values(
        ["SHARE_CODE", f"Total Shares ({curr_date})", "INVESTOR_NAME"],
        ascending=[True, False, True],
    ).reset_index(drop=True)
    df_changes.insert(0, "No", range(1, len(df_changes) + 1))

    if not df_changes.empty:
        df_changes.to_csv(csv_path, index=False)
        if log_callback:
            log_callback(f"Done. Found {len(df_changes)} changed rows (vs {prev_date}).")
    else:
        if log_callback:
            log_callback(f"Done. No changes found compared to {prev_date}.")

    print(f"Parsed 1% diff and saved CSV to {csv_path}")
    return df_changes


def parse_shareholder_excel(excel_path: str, log_callback=None) -> pd.DataFrame:
    """
    Parse a shareholder ownership Excel file from IDX (Pemegang Saham di atas 5%) and
    return a cleaned DataFrame containing relevant information.
    """
    excel_filename = os.path.basename(excel_path)
    csv_filename = os.path.splitext(excel_filename)[0] + ".csv"
    csv_path = os.path.join(RESULT_DIR, csv_filename)

    if os.path.exists(csv_path):
        if log_callback:
            log_callback(f"CSV already exists, loading from {csv_path}")
        print(f"CSV already exists, loading from {csv_path}")
        return _read_cached_csv(csv_path)

    if log_callback:
        log_callback(f"Parsing Excel file: {excel_filename}...")
    print(f"Parsing Excel file: {excel_filename}...")

    df_raw = pd.read_excel(excel_path, header=None)

    # Find header row
    header1_idx = -1
    for idx, row in df_raw.iterrows():
        row_str = " ".join([str(x) for x in row if pd.notna(x)]).lower()
        if "kode efek" in row_str and "nama emiten" in row_str:
            header1_idx = idx
            break

    if header1_idx == -1:
        raise ValueError("Could not find header row in Excel")

    raw_header = df_raw.iloc[header1_idx].tolist()
    sub_header = df_raw.iloc[header1_idx + 1].tolist()

    final_header = []
    i = 0
    while i < len(raw_header):
        h = str(raw_header[i]).strip() if pd.notna(raw_header[i]) else ""
        if "kepemilikan per" in h.lower():
            m = re.search(r"(\d{1,2}-[A-Za-z]{3}-\d{4})", h)
            date_str = m.group(1).upper() if m else "Date"
            
            group_end = i + 1
            while group_end < len(raw_header) and (pd.isna(raw_header[group_end]) or str(raw_header[group_end]).strip() == ""):
                group_end += 1
                
            sub_cols = []
            j = i
            while j < group_end and j < len(sub_header):
                sh_val = str(sub_header[j]).strip() if pd.notna(sub_header[j]) else ""
                if sh_val:
                    sub_cols.append(sh_val)
                j += 1
                
            if sub_cols:
                for sc in sub_cols:
                    final_header.append(f"{sc} ({date_str})")
                i += len(sub_cols)
            else:
                final_header.extend([
                    f"Jumlah Saham ({date_str})",
                    f"Saham Gabungan Per Investor ({date_str})",
                    f"Persentase Kepemilikan Per Investor (%) ({date_str})"
                ])
                i += 3
        else:
            if h:
                final_header.append(h)
            else:
                final_header.append(f"Col_{i}")
            i += 1

    # Slice data rows
    df_data = df_raw.iloc[header1_idx + 2:].copy()
    df_data.columns = final_header

    # Clean nan values to actual NaN
    df_data = df_data.replace(["None", "none", "", "nan", "NaN"], np.nan)

    # Forward fill for grouped fields: No, Kode Efek, Nama Emiten, Nama Pemegang Saham
    for col in ["No", "Kode Efek", "Nama Emiten", "Nama Pemegang Saham"]:
        if col in df_data.columns:
            df_data[col] = df_data[col].ffill()

    # Filter out rows where Kode Efek is not a 4-letter uppercase code
    if "Kode Efek" in df_data.columns:
        df_data = df_data[df_data["Kode Efek"].astype(str).str.match(r"^[A-Z0-9]{4}$", na=False)]

    # Drop unnecessary columns
    for col in ["Alamat", "Alamat (Lanjutan)", "Domisili"]:
        if col in df_data.columns:
            df_data = df_data.drop(columns=[col])

    # Clean and convert numeric columns
    for col in df_data.columns:
        if col not in ["No", "Kode Efek", "Nama Emiten", "Nama Pemegang Rekening Efek", "Nama Pemegang Saham", "Nama Rekening Efek", "Kebangsaan", "Status (Lokal/Asing)"]:
            df_data[col] = df_data[col].astype(str).str.replace(",", "", regex=False)
            df_data[col] = pd.to_numeric(df_data[col], errors="coerce").fillna(0.0)

    # Filter by Perubahan != 0
    if "Perubahan" in df_data.columns:
        df_changes = df_data[df_data["Perubahan"] != 0].copy()
    else:
        perc_cols = [c for c in df_data.columns if "Persentase" in c]
        if len(perc_cols) >= 2:
            df_data["Perubahan"] = df_data[perc_cols[-1]] - df_data[perc_cols[-2]]
            df_changes = df_data[df_data["Perubahan"] != 0].copy()
        else:
            df_changes = df_data.copy()

    # Save CSV for next time
    if not df_changes.empty:
        df_changes.to_csv(csv_path, index=False)
        if log_callback:
            log_callback(f"Done. Found {len(df_changes)} affected rows.")
    else:
        if log_callback:
            log_callback("Done. No changes found in this Excel file.")

    print(f"Parsed and saved CSV to {csv_path}")
    return df_changes


def parse_shareholder_pdf(
    pdf_path: str,
    log_callback=None,
    data_type: str = "5%",
    previous_path: str | None = None,
) -> pd.DataFrame:
    """
    Parse a shareholder ownership file (PDF or Excel) from IDX (5% or 1%) and
    return a cleaned DataFrame containing relevant information.
    Skips parsing if CSV already exists in the results folder.

    Args:
        pdf_path (str): Path to the PDF or Excel file
        log_callback (callable | None): Optional status logger
        data_type (str): "5%" or "1%"
        previous_path (str | None): Optional previous-month 1% Excel path for MoM comparison

    Returns:
        pd.DataFrame: Filtered DataFrame of affected emitens
    """
    is_one_percent = data_type == "1%" or "satu-persen" in os.path.basename(pdf_path).lower()
    if pdf_path.lower().endswith((".xlsx", ".xls")):
        if is_one_percent:
            return parse_one_percent_excel(
                pdf_path,
                previous_excel_path=previous_path,
                log_callback=log_callback,
            )
        return parse_shareholder_excel(pdf_path, log_callback)

    # Determine corresponding CSV path
    pdf_filename = os.path.basename(pdf_path)
    csv_filename = os.path.splitext(pdf_filename)[0] + ".csv"
    csv_path = os.path.join(RESULT_DIR, csv_filename)

    if os.path.exists(csv_path):
        if log_callback:
            log_callback(f"CSV already exists, loading from {csv_path}")
        print(f"CSV already exists, loading from {csv_path}")

        return _read_cached_csv(csv_path)

    # --- Parse PDF ---
    all_rows = []
    final_header = []

    with pdfplumber.open(pdf_path) as pdf:
        total_pages = len(pdf.pages)
        
        for idx, page in enumerate(pdf.pages, start=1):
            if log_callback:
                log_callback(f"Scanning page {idx} of {total_pages}...")
            
            tables = page.extract_tables()
            if not tables:
                continue

            for table in tables:
                if not table or len(table) < 2:
                    continue

                # Check if this table contains our data by looking for keywords in the first few rows
                is_data_table = False
                header_row_idx = -1
                
                for r_idx, row in enumerate(table[:5]): # check first 5 rows of the table
                    row_str = " ".join([str(cell) for cell in row if cell]).lower()
                    if "kode efek" in row_str or "nama emiten" in row_str or ("efek" in row_str and len(row) >= 10):
                        is_data_table = True
                        header_row_idx = r_idx
                        break
                
                if not is_data_table and not final_header:
                    continue # Skip intro tables

                if not final_header:
                    raw_header = table[header_row_idx]
                    # Get sub-header row (the row below the main header, for multi-level headers)
                    sub_header = table[header_row_idx + 1] if header_row_idx + 1 < len(table) else []

                    # Clean header
                    i = 0
                    while i < len(raw_header):
                        h = (raw_header[i] or "").strip().replace("\n", " ")
                        if "kepemilikan per" in h.lower():
                            m = re.search(r"(\d{1,2}-[A-Z]{3}-\d{4})", h)
                            date_str = m.group(1) if m else "Date"

                            # Find where this Kepemilikan group ends in the main header
                            group_end = i + 1
                            while group_end < len(raw_header) and (not raw_header[group_end] or not raw_header[group_end].strip()):
                                group_end += 1

                            # Count sub-columns from the sub-header row, bounded by the next main header column
                            sub_cols = []
                            j = i
                            while j < group_end and j < len(sub_header) and sub_header[j] and sub_header[j].strip():
                                sub_cols.append(sub_header[j].strip().replace("\n", " "))
                                j += 1

                            if sub_cols:
                                for sc in sub_cols:
                                    final_header.append(f"{sc} ({date_str})")
                                i += len(sub_cols)
                            else:
                                # Fallback: assume 3 sub-columns (old format without extra columns)
                                final_header.extend([
                                    f"Jumlah Saham ({date_str})",
                                    f"Saham Gabungan ({date_str})",
                                    f"Persentase ({date_str})"
                                ])
                                i += 3
                        else:
                            if h:
                                final_header.append(h)
                            else:
                                final_header.append(f"Col_{i}")
                            i += 1

                    # Fix common garbled header names from PDF text extraction
                    header_fixes = {
                        "keofedke": "Kode Efek",
                        "(loksatal/taussi ng)": "Status (Lokal/Asing)",
                    }
                    final_header = [header_fixes.get(h.strip().lower(), h) for h in final_header]

                    data = table[header_row_idx + 1:]
                else:
                    # On subsequent pages/tables, skip rows that look like headers
                    first_row_str = " ".join([str(x) for x in table[0] if x]).lower()
                    if "kode efek" in first_row_str or "nama emiten" in first_row_str or ("efek" in first_row_str and len(table[0]) >= 10):
                        data = table[1:]
                    else:
                        data = table
                
                # Only add rows that have content and roughly match header length
                for row in data:
                    if any(row) and len([c for c in row if c]) > 2:
                        all_rows.append(row)

    if not all_rows:
        if log_callback:
            log_callback("No valid data table found in PDF.")
        return pd.DataFrame()

    # Ensure all rows have the same length as final_header
    cleaned_rows = []
    for r in all_rows:
        if len(r) == len(final_header):
            cleaned_rows.append(r)
        elif len(r) > len(final_header):
            cleaned_rows.append(r[:len(final_header)])
        else:
            cleaned_rows.append(r + [None] * (len(final_header) - len(r)))

    df = pd.DataFrame(cleaned_rows, columns=final_header)
    
    # Filter out rows where 'Kode Efek' is not a valid code (usually 4 uppercase letters)
    if "Kode Efek" in df.columns:
        df = df[df["Kode Efek"].astype(str).str.match(r"^[A-Z0-9]{4}$", na=False)]


    # Drop unnecessary columns
    for col in ["Alamat", "Alamat (Lanjutan)", "Domisili"]:
        if col in df.columns:
            df = df.drop(columns=[col])

    # Clean string data
    for col in df.columns:
        df[col] = (
            df[col]
            .astype(str)
            .str.strip()
            .replace(["None", "none", "", "nan"], np.nan)
        )

    # Convert numeric columns (use startswith to avoid matching "Nama Pemegang Saham" etc.)
    for col in df.columns:
        if col.startswith("Jumlah") or col.startswith("Saham") or "Persentase" in col or col == "Perubahan":
            df[col] = df[col].str.replace(",", "", regex=False)
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0)

    # Identify the change column
    # If the PDF already has a 'Perubahan' column, use it.
    if "Perubahan" in df.columns:
        # Some rows might have Perubahan as a string '0' or a number 0
        filtered_df = df[df["Perubahan"] != 0].copy()
    else:
        # Fallback to calculating from percentage columns if Perubahan doesn't exist
        perc_cols = [c for c in df.columns if "Persentase" in c]
        if len(perc_cols) >= 2:
            prev_col, curr_col = perc_cols[-2], perc_cols[-1]
            df["Perubahan"] = df[curr_col] - df[prev_col]
            filtered_df = df[df["Perubahan"] != 0].copy()
        else:
            filtered_df = df.copy()

    # Save CSV for next time
    if not filtered_df.empty:
        filtered_df.to_csv(csv_path, index=False)
        if log_callback:
            log_callback(f"Done. Found {len(filtered_df)} affected rows.")
    else:
        if log_callback:
            log_callback("Done. No changes found in this PDF.")
    
    print(f"Parsed and saved CSV to {csv_path}")
    return filtered_df
