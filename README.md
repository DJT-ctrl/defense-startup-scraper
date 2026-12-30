# Defense Startup Website Scraper (Zero AI)

A lightweight Python scraper (`requests` + `beautifulsoup4`) that collects startup websites from public VC portfolio pages, flags defense and dual-use companies via keyword matching, and extracts public contact emails from each startup's website.

## Files
- `scrape_startups.py` — main scraper script (no LLMs, no paid APIs, no database)
- `vc_sites.txt` — **edit this file** to add or remove investment firm portfolio URLs
- `data/startups.csv` — all unique startup websites found, tagged with `is_defense`, `defense_keywords`, `emails`, and `email_source`
- `data/defense_startups.csv` — filtered list containing only rows where `is_defense` is `yes`

## Adding Investment Company Sites
Open `vc_sites.txt` and paste one portfolio URL per line (no Python edits needed):

```text
# Lines starting with # and blank lines are ignored
https://example-vc.com/portfolio
another-vc.co.uk/companies
```

Invalid URLs are skipped with a warning, and duplicate URLs are ignored automatically.

## Running
```bash
pip install -r requirements.txt

# Test run (e.g. first 10 unique startups)
python3 scrape_startups.py --limit 10

# Larger run (e.g. ~60 unique startups)
python3 scrape_startups.py --limit 60

# Full run across every URL in vc_sites.txt
python3 scrape_startups.py
```

Optional flags:
- `--sites-file path/to/sites.txt` (default: `vc_sites.txt`)
- `--output-dir path/to/output` (default: `data/`)
- `--limit N` (stop after collecting `N` unique startup domains)

## Notes
- Some VC portfolio sites are JavaScript-rendered (SPAs) or return TLS/bot-block errors; the script prints each failing site and its reason at the end of a run.
- On macOS, system Python 3.9 uses LibreSSL, which can fail TLS handshakes on some sites (e.g. `nif.fund`). Using Python 3.11+ with OpenSSL avoids this.
- Outreach-style emails (`contact@`, `info@`, `hello@`, `sales@`) matching the startup's domain are ranked ahead of `privacy@`, `dpo@`, and `careers@`.
