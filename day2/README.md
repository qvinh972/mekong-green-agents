# BigQuery Release Notes Viewer

A lightweight **Python Flask** + plain **HTML, JavaScript, and CSS** web app that fetches the official BigQuery Atom release notes feed (`https://docs.cloud.google.com/feeds/bigquery-release-notes.xml`), lets you refresh with a spinner, filter/search updates, select any individual update, and compose a post on X (Twitter).

## Features

- Live Atom XML parsing via Python's standard library (`urllib.request`, `xml.etree.ElementTree`, `html.parser`) with safe allowlist HTML sanitization
- In-memory caching (5-minute TTL) with a **Refresh** button and animated spinner that forces a fresh fetch
- Individual updates grouped by date and split by category (`Feature`, `Change`, `Announcement`, `Security`, `Breaking`, `Deprecated`)
- Instant keyword search and category filter chips
- Select any update to open a pre-filled **Tweet Composer** with editable text, optional source link toggle, X-accurate 280-character counter (counting links as 23 chars), copy-to-clipboard button, and **Post on X** intent link

## Run Locally

```powershell
# 1. Install Python (if not already installed)
winget install Python.Python.3.12

# 2. Install Flask (virtual environment recommended)
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 3. Start the server
python app.py
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000) in your browser.
