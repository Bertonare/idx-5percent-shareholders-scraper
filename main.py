from datetime import datetime
import threading
from tkinter import ttk
import pandas as pd
import ttkbootstrap as tb
from ttkbootstrap.constants import *
from ttkbootstrap.dialogs import Messagebox
from ttkbootstrap.tooltip import ToolTip
from pdf_parser import parse_shareholder_pdf
from idx_fetcher import fetch_idx_pdf
from helper import resource_path

# ---------- Window & state ----------
root = tb.Window(themename="litera")
root.iconbitmap(resource_path("assets/app.ico"))
root.title("IDX Shareholder Parser")
root.geometry("1100x680")

dataset_var = tb.StringVar(value="5%")  # '5%' or '1%'
mode_var = tb.StringVar(value="latest")  # 'latest' or 'exact'
simple_view_var = tb.BooleanVar(value=True)
search_var = tb.StringVar()
table_df = pd.DataFrame()
search_after_id = None
status_clear_after_id = None

SEARCH_COLUMNS = [
    "Kode Efek",
    "Nama Emiten",
    "Nama Pemegang Saham",
    "Nama Pemegang Rekening Efek",
    "SHARE_CODE",
    "ISSUER_NAME",
    "INVESTOR_NAME",
]

# ---------- Helper UI state ----------


def set_ui_state(state):
    fetch_button.config(state=state)
    radio_5pct.config(state=state)
    radio_1pct.config(state=state)
    radio_latest.config(state=state)
    radio_exact.config(state=state)
    date_entry.config(state=(state if mode_var.get() == "exact" else DISABLED))
    simple_view_check.config(state=state)
    search_entry.config(state=state)
    clear_filter_button.config(state=state)


def schedule_status_clear():
    global status_clear_after_id
    if status_clear_after_id is not None:
        root.after_cancel(status_clear_after_id)
    status_clear_after_id = root.after(
        5000, lambda: fetch_status_label.config(text="", bootstyle="info")
    )


def log_to_label(text):
    root.after(0, lambda: fetch_status_label.config(text=text, bootstyle="info"))

# ---------- Fetch / parse ----------


def fetch_parse_thread(exact_date, current_dataset):
    try:
        result = fetch_idx_pdf(exact_date=exact_date, data_type=current_dataset)
        df = parse_shareholder_pdf(
            result["savedPath"],
            log_to_label,
            data_type=result.get("dataType", current_dataset),
            previous_path=result.get("previousSavedPath"),
        )

        def on_success():
            global table_df
            table_df = df
            display_table(table_df)
            set_ui_state(NORMAL)
            schedule_status_clear()

        root.after(0, on_success)
    except Exception as e:
        error_msg = str(e)

        def on_error():
            Messagebox.show_error(error_msg, "Error")
            fetch_status_label.config(text="Error occurred.", bootstyle="danger")
            set_ui_state(NORMAL)
            schedule_status_clear()

        root.after(0, on_error)


def fetch_and_parse():
    global status_clear_after_id
    if status_clear_after_id is not None:
        root.after_cancel(status_clear_after_id)
        status_clear_after_id = None

    current_mode = mode_var.get()
    current_dataset = dataset_var.get()

    exact_date = None
    if current_mode == "exact":
        text = date_entry.get().strip()
        if not text:
            Messagebox.show_error("Please enter a date (YYYY-MM-DD)", "Invalid Date")
            return
        try:
            exact_date = datetime.strptime(text, "%Y-%m-%d").strftime("%Y%m%d")
        except ValueError:
            Messagebox.show_error("Date format must be YYYY-MM-DD", "Invalid Date")
            return

    set_ui_state(DISABLED)
    fetch_status_label.config(text=f"Fetching {current_dataset} data...", bootstyle="info")
    threading.Thread(
        target=fetch_parse_thread,
        args=(exact_date, current_dataset),
        daemon=True,
    ).start()

# ---------- Filter & display table ----------


def filter_dataframe(df: pd.DataFrame, query: str) -> pd.DataFrame:
    q = query.strip().lower()
    if df.empty or not q:
        return df

    cols = [c for c in SEARCH_COLUMNS if c in df.columns]
    if not cols:
        return df

    mask = pd.Series(False, index=df.index)
    for col in cols:
        mask = mask | df[col].fillna("").astype(str).str.lower().str.contains(q, regex=False)
    return df[mask]


def get_simple_columns(df: pd.DataFrame) -> list[str]:
    if "SHARE_CODE" in df.columns:
        total_cols = [c for c in df.columns if c.startswith("Total Shares (")]
        pct_cols = [c for c in df.columns if c.startswith("Percentage (")]
        cols = ["No", "SHARE_CODE", "INVESTOR_NAME"]
        if total_cols:
            cols.append(total_cols[-1])
        elif "TOTAL_HOLDING_SHARES" in df.columns:
            cols.append("TOTAL_HOLDING_SHARES")
        if pct_cols:
            cols.append(pct_cols[-1])
        elif "PERCENTAGE" in df.columns:
            cols.append("PERCENTAGE")
        for extra in ("Perubahan", "Perubahan (%)"):
            if extra in df.columns:
                cols.append(extra)
        return [c for c in cols if c in df.columns]

    simple_cols = ["No", "Kode Efek", "Nama Pemegang Rekening Efek", "Perubahan"]
    return [c for c in simple_cols if c in df.columns]


def display_table(df: pd.DataFrame):
    for w in table_frame.winfo_children():
        w.destroy()

    if df.empty:
        row_count_label.config(text="")
        tb.Label(table_frame, text="No data to display",
                 anchor="w").pack(fill="x", padx=10, pady=10)
        return

    filtered_df = filter_dataframe(df, search_var.get())
    if len(filtered_df) != len(df):
        row_count_label.config(text=f"Showing {len(filtered_df):,} / {len(df):,} rows")
    else:
        row_count_label.config(text=f"{len(df):,} rows")

    if filtered_df.empty:
        tb.Label(table_frame, text="No rows match the current filter",
                 anchor="w").pack(fill="x", padx=10, pady=10)
        return

    if "No" not in filtered_df.columns:
        filtered_df = filtered_df.copy()
        filtered_df.insert(0, "No", range(1, len(filtered_df) + 1))

    if simple_view_var.get():
        visible_cols = get_simple_columns(filtered_df)
    else:
        visible_cols = list(filtered_df.columns)

    container = tb.Frame(table_frame)
    container.pack(fill="both", expand=True, padx=8, pady=6)

    vscroll = tb.Scrollbar(container, orient="vertical")
    vscroll.pack(side="right", fill="y")
    hscroll = tb.Scrollbar(container, orient="horizontal")
    hscroll.pack(side="bottom", fill="x")

    tree = tb.Treeview(
        container,
        columns=visible_cols,
        show="headings",
        yscrollcommand=vscroll.set,
        xscrollcommand=hscroll.set,
        bootstyle="info"
    )
    tree.pack(fill="both", expand=True)

    vscroll.config(command=tree.yview)
    hscroll.config(command=tree.xview)

    numeric_cols = filtered_df.select_dtypes(include=['number']).columns.tolist()
    ticker_col = "SHARE_CODE" if "SHARE_CODE" in filtered_df.columns else "Kode Efek"

    for col in visible_cols:
        if col == "No":
            tree.column(col, width=70, anchor="center", stretch=False)
        elif col in ("Kode Efek", "SHARE_CODE"):
            tree.column(col, width=100, anchor="center", stretch=False)
        elif col in numeric_cols:
            tree.column(col, width=140, anchor="e", stretch=True)
        else:
            tree.column(col, width=220, anchor="w", stretch=True)
        tree.heading(col, text=col)

    tree.tag_configure("pos", foreground="green")
    tree.tag_configure("neg", foreground="red")
    tree.tag_configure("zero", foreground="black")

    prev_emiten = None
    rows = []
    for _, row in filtered_df.iterrows():
        current_emiten = row.get(ticker_col, "")
        if prev_emiten is not None and current_emiten != prev_emiten:
            sep = ["-"*10] * len(visible_cols)
            rows.append((sep, "sep"))

        vals = []
        for col in visible_cols:
            val = row.get(col, "")
            if pd.isna(val):
                val = ""
            elif col == "No":
                try:
                    val = str(int(val))
                except Exception:
                    val = str(val)
            elif col in numeric_cols:
                try:
                    if isinstance(val, float) and not val.is_integer():
                        val = f"{val:,.2f}"
                    else:
                        val = f"{int(val):,}".replace(",", ".")
                except Exception:
                    val = str(val)
            else:
                val = str(val)
            vals.append(val)

        tag = "zero"
        if "Perubahan" in filtered_df.columns:
            try:
                raw = row.get("Perubahan", 0)
                if pd.isna(raw) or raw == 0:
                    tag = "zero"
                elif raw > 0:
                    tag = "pos"
                else:
                    tag = "neg"
            except Exception:
                tag = "zero"

        rows.append((vals, tag))
        prev_emiten = current_emiten

    for i, (vals, tag) in enumerate(rows):
        if tag == "sep":
            tree.insert("", "end", values=vals)
        else:
            tree.insert("", "end", values=vals, tags=(tag,))
        if i % 500 == 0:
            tree.update_idletasks()

# ---------- Toggle / filter handlers ----------


def toggle_date_picker():
    if mode_var.get() == "exact":
        date_entry.config(state=NORMAL)
    else:
        date_entry.config(state=DISABLED)


def on_dataset_change():
    if dataset_var.get() == "1%":
        date_tooltip.text = "Enter any date in target month (YYYY-MM-DD) for 1% monthly report"
    else:
        date_tooltip.text = "Enter date in YYYY-MM-DD format for 5% daily report"


def toggle_view():
    if not table_df.empty:
        display_table(table_df)


def on_search_change(*_):
    global search_after_id
    if search_after_id is not None:
        root.after_cancel(search_after_id)
    if not table_df.empty:
        search_after_id = root.after(150, lambda: display_table(table_df))


def clear_search():
    if search_var.get():
        search_var.set("")

# ---------- Layout ----------


top_frame = tb.Frame(root)
top_frame.pack(fill="x", padx=10, pady=8)

# Row 1: Dataset threshold + Fetch mode + optional date
mode_row = tb.Frame(top_frame)
mode_row.pack(fill="x", pady=(0, 6))

tb.Label(mode_row, text="Data Type:",
         style=HEADINGS).pack(side="left", padx=(0, 6))

radio_5pct = tb.Radiobutton(mode_row, text="> 5% (Daily)", variable=dataset_var, value="5%",
                            command=on_dataset_change, bootstyle="primary-toolbutton")
radio_5pct.pack(side="left", padx=4)

radio_1pct = tb.Radiobutton(mode_row, text="> 1% (Monthly)", variable=dataset_var, value="1%",
                            command=on_dataset_change, bootstyle="primary-toolbutton")
radio_1pct.pack(side="left", padx=4)

tb.Separator(mode_row, orient="vertical").pack(
    side="left", fill="y", padx=10, pady=2)

tb.Label(mode_row, text="Fetch Mode:",
         style=HEADINGS).pack(side="left", padx=(0, 6))

radio_latest = tb.Radiobutton(mode_row, text="Latest", variable=mode_var, value="latest",
                              command=toggle_date_picker, bootstyle="info-toolbutton")
radio_latest.pack(side="left", padx=4)

radio_exact = tb.Radiobutton(mode_row, text="Pick Exact Date", variable=mode_var, value="exact",
                             command=toggle_date_picker, bootstyle="info-toolbutton")
radio_exact.pack(side="left", padx=4)

date_frame = tb.Frame(mode_row)
date_frame.pack(side="left", padx=8)

date_entry = tb.Entry(date_frame, width=12)
date_entry.pack(side="left")
date_entry.insert(0, datetime.today().strftime("%Y-%m-%d"))
date_entry.config(state=DISABLED)

date_tooltip = ToolTip(
    date_entry,
    text="Enter date in YYYY-MM-DD format for 5% daily report",
    bootstyle=(INFO, INVERSE),
)

# Row 2: Fetch button + simple view + search filter + status
action_row = tb.Frame(top_frame)
action_row.pack(fill="x")

fetch_button = tb.Button(action_row, text="Fetch",
                         command=fetch_and_parse, bootstyle="primary")
fetch_button.pack(side="left")

simple_view_check = tb.Checkbutton(action_row, text="Simple View", variable=simple_view_var,
                                   command=toggle_view, bootstyle="success-roundtoggle")
simple_view_check.pack(side="left", padx=12)

tb.Separator(action_row, orient="vertical").pack(
    side="left", fill="y", padx=8, pady=2)

tb.Label(action_row, text="Filter:").pack(side="left", padx=(4, 4))

search_entry = tb.Entry(action_row, textvariable=search_var, width=22)
search_entry.pack(side="left", padx=(0, 4))
ToolTip(search_entry, text="Filter by ticker code (e.g. BBCA) or investor/issuer name",
        bootstyle=(INFO, INVERSE))

clear_filter_button = tb.Button(action_row, text="Clear", command=clear_search,
                                bootstyle="secondary-outline")
clear_filter_button.pack(side="left", padx=(0, 8))

search_var.trace_add("write", on_search_change)

row_count_label = tb.Label(action_row, text="", bootstyle="secondary")
row_count_label.pack(side="left", padx=6)

fetch_status_label = tb.Label(action_row, text="", bootstyle="info")
fetch_status_label.pack(side="left", padx=10)
ttk.Separator(root, orient='horizontal').pack(fill='x', padx=10, pady=(5, 5))

# Table frame
table_frame = tb.Frame(root)
table_frame.pack(fill="both", expand=True, padx=10, pady=8)

root.mainloop()
