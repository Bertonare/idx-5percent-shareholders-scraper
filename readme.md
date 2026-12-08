# IDX Shareholder Parser

A desktop GUI tool for fetching and parsing **> 5% (daily)** and **> 1% (monthly)** shareholder disclosures from the Indonesia Stock Exchange (IDX). The application identifies shareholders with ownership changes (`Perubahan`) and displays them in a structured table with automatic CSV export.

<p align="center">
  <img src="https://i.imgur.com/VJWgyfH.png" alt="IDX Shareholder Parser Screenshot" width="550">
  <br>
  <em>Simple view</em>
</p>

<p align="center">
  <img src="https://i.imgur.com/SIFcBrw.png" alt="IDX Shareholder Parser Screenshot" width="900">
  <br>
  <em>Detailed view</em>
</p>

## Run Without Installation (Windows Only)

To use the app, simply **download the latest ZIP release** from the **Releases** section and run the .exe file.

## Features

- Switch between **> 5% (Daily)** and **> 1% (Monthly)** IDX shareholder disclosures
- Fetch the **Latest** disclosure or use **Pick Exact Date** (matches exact date for 5% and target month for 1%)
- Automatically parse IDX Excel (`.xlsx`) and legacy PDF disclosures
- Computes month-over-month `Perubahan` for 1% reports by comparing against the previous month's disclosure
- Highlights ownership changes in green/red and supports toggling between **Simple View** and detailed columns
- Live **Filter** box to search by ticker code (`Kode Efek` / `SHARE_CODE`), investor name, or issuer name
- Caches downloaded files in `downloads/` and parsed CSV results in `results/`

## Environment

- **Python:** 3.13.7
- **Platform:** Windows / Linux / macOS

## Requirements

Install all dependencies using the provided `requirements.txt` file:

```bash
pip install -r requirements.txt
```

## Credits

All credits goes to Hengky Adinata and Remora Trader

## Support My Next Stoploss

Support me — or at least my next losing trade XD

[![Saweria](https://img.shields.io/badge/Donate-Saweria-orange)](https://saweria.co/araafario)
