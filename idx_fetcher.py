import os
from datetime import datetime
import cloudscraper

BASE_URL = "https://www.idx.co.id/primary/list/id/perusahaan-tercatat/data-kepemilikan-saham/"
DOWNLOAD_DIR = "downloads"


def _matches_data_type(item: dict, data_type: str) -> bool:
    desc = (item.get("Description") or "").lower()
    url = (item.get("Prospectus") or "").lower()
    if not url:
        return False

    if data_type == "5%":
        return (
            "lima-persen" in url
            or "di atas 5%" in desc
            or "diatas 5%" in desc
            or "5%" in desc
        )
    if data_type == "1%":
        return (
            "satu-persen" in url
            or "di atas 1%" in desc
            or "diatas 1%" in desc
            or "1%" in desc
        )
    raise ValueError(f"Unsupported data_type: {data_type}")


def _extract_date_str(listing_date: str) -> str:
    if len(listing_date) >= 10:
        return datetime.strptime(listing_date[:10], "%Y-%m-%d").strftime("%Y%m%d")
    return datetime.today().strftime("%Y%m%d")


def _cached_file_matches_type(filename: str, data_type: str) -> bool:
    lower = filename.lower()
    if data_type == "1%":
        return "satu-persen" in lower
    return (
        "lima-persen" in lower
        or (
            "satu-persen" not in lower
            and "klasifikasi" not in lower
            and "tipe" not in lower
        )
    )


def _download_or_use_cache(scraper, item: dict, data_type: str) -> dict:
    description = item.get("Description", "")
    attachment_url = item.get("Prospectus", "")
    listing_date = item.get("ListingDate", "")
    date_str = _extract_date_str(listing_date)

    original_filename = attachment_url.split("/")[-1] if "/" in attachment_url else "data.xlsx"
    file_name = f"{date_str}_{original_filename}"
    save_path = os.path.join(DOWNLOAD_DIR, file_name)

    os.makedirs(DOWNLOAD_DIR, exist_ok=True)

    if os.path.exists(save_path):
        print(f"File already exists for date {date_str} ({data_type}), skipping download.")
        return {
            "title": description,
            "announcementDate": listing_date,
            "attachmentUrl": attachment_url,
            "fileName": file_name,
            "savedPath": save_path,
        }

    existing_files = os.listdir(DOWNLOAD_DIR)
    matching_files = [
        f for f in existing_files
        if f.startswith(date_str) and _cached_file_matches_type(f, data_type)
    ]

    if matching_files:
        saved_filename = matching_files[0]
        cached_path = os.path.join(DOWNLOAD_DIR, saved_filename)
        print(f"File already exists for date {date_str} ({data_type}), skipping download.")
        return {
            "title": description,
            "announcementDate": listing_date,
            "attachmentUrl": attachment_url,
            "fileName": saved_filename,
            "savedPath": cached_path,
        }

    print(f"Downloading {file_name} from {attachment_url} ...")
    response = scraper.get(attachment_url, timeout=60)
    response.raise_for_status()
    with open(save_path, "wb") as f:
        f.write(response.content)
    print(f"Saved to {save_path}")

    return {
        "title": description,
        "announcementDate": listing_date,
        "attachmentUrl": attachment_url,
        "fileName": file_name,
        "savedPath": save_path,
    }


def fetch_idx_pdf(exact_date=None, data_type="5%"):
    """
    Fetch IDX 5% or 1% shareholder data from the IDX endpoint.
    Automatically skips download if file already exists for the same date and data type.

    Parameters
    ----------
    exact_date : str | None
        If None -> fetch latest.
        If given -> YYYYMMDD. For 5%, matches exact date; for 1%, matches the month (YYYYMM).
    data_type : str
        "5%" (daily) or "1%" (monthly).

    Returns
    -------
    dict
        {
            'title', 'announcementDate', 'attachmentUrl',
            'fileName', 'savedPath', 'dataType',
            'previousSavedPath', 'previousDate'
        }

    Raises
    ------
    ValueError
        If no data found or data_type is invalid.
    """
    if data_type not in ("5%", "1%"):
        raise ValueError(f"Unsupported data_type '{data_type}'. Expected '5%' or '1%'.")

    scraper = cloudscraper.create_scraper()

    current_year = datetime.today().year
    if exact_date:
        target_year = int(exact_date[:4])
        # For 1% mode we also inspect the previous year so January can compare against December.
        years_to_check = [target_year, target_year - 1] if data_type == "1%" else [target_year]
    else:
        years_to_check = [current_year, current_year - 1]

    items = []
    for yr in years_to_check:
        url = f"{BASE_URL}?start=0&length=9999&year={yr}"
        is_primary_year = bool(exact_date and yr == int(exact_date[:4]))
        try:
            response = scraper.get(url, timeout=30)
            if is_primary_year:
                response.raise_for_status()
            if response.status_code == 200:
                items.extend(response.json().get("items", []))
        except Exception:
            if is_primary_year:
                raise

    filtered_items = [item for item in items if _matches_data_type(item, data_type)]
    filtered_items.sort(key=lambda x: x.get("ListingDate", ""), reverse=True)

    target_idx = None
    if exact_date:
        for idx, item in enumerate(filtered_items):
            date_str = _extract_date_str(item.get("ListingDate", ""))
            if data_type == "1%":
                if date_str[:6] == exact_date[:6]:
                    target_idx = idx
                    break
            elif date_str == exact_date:
                target_idx = idx
                break
    elif filtered_items:
        target_idx = 0

    if target_idx is None:
        if exact_date and data_type == "5%" and os.path.isdir(DOWNLOAD_DIR):
            matching_local = [
                f for f in sorted(os.listdir(DOWNLOAD_DIR))
                if f.startswith(exact_date) and _cached_file_matches_type(f, "5%")
            ]
            if matching_local:
                saved_filename = matching_local[0]
                return {
                    "title": saved_filename,
                    "announcementDate": f"{exact_date[:4]}-{exact_date[4:6]}-{exact_date[6:8]}",
                    "attachmentUrl": "",
                    "fileName": saved_filename,
                    "savedPath": os.path.join(DOWNLOAD_DIR, saved_filename),
                    "dataType": data_type,
                    "previousSavedPath": None,
                    "previousDate": None,
                }
        raise ValueError(
            f"No {data_type} shareholder data found for the given parameters (exact_date: {exact_date})"
        )

    target_item = filtered_items[target_idx]
    result = _download_or_use_cache(scraper, target_item, data_type)
    result["dataType"] = data_type
    result["previousSavedPath"] = None
    result["previousDate"] = None

    if data_type == "1%":
        target_ym = _extract_date_str(target_item.get("ListingDate", ""))[:6]
        prev_item = next(
            (
                item for item in filtered_items[target_idx + 1:]
                if _extract_date_str(item.get("ListingDate", ""))[:6] < target_ym
            ),
            None,
        )
        if prev_item is not None:
            prev_result = _download_or_use_cache(scraper, prev_item, data_type)
            result["previousSavedPath"] = prev_result["savedPath"]
            result["previousDate"] = prev_result["announcementDate"]

    return result
