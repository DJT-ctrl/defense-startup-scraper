from __future__ import annotations

import argparse
import csv
import re
import time
from pathlib import Path
from urllib.parse import unquote, urldefrag, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_SITES_FILE = BASE_DIR / "vc_sites.txt"
DEFAULT_OUTPUT_DIR = BASE_DIR / "data"

# Keywords used to flag defense & dual-use startups (case-insensitive, whole-word match)
DEFENSE_KEYWORDS = [
    "defense", "defence", "defensetech", "defencetech", "defense tech", "defence tech",
    "military", "armed forces", "ministry of defence", "ministry of defense", "uk mod",
    "department of defense", "dod", "pentagon", "nato", "diana", "darpa",
    "warfare", "warfighter", "warfighting", "tactical", "combat", "battlefield",
    "dual-use", "dual use", "national security", "homeland security", "security clearance",
    "isr", "c4isr", "c4i", "sigint", "geoint", "osint", "reconnaissance", "surveillance",
    "command and control", "situational awareness", "electronic warfare", "force protection",
    "drone", "drones", "uav", "uavs", "uas", "uncrewed", "unmanned",
    "counter-drone", "counter-uas", "c-uas", "ugv", "usv", "auv", "swarm",
    "autonomous systems", "munition", "munitions", "weapon", "weapons",
    "missile", "missiles", "air defense", "air defence", "missile defense", "missile defence",
    "ballistic", "hypersonic", "radar", "sonar", "subsea", "undersea",
    "maritime security", "space defense", "space defence", "space domain awareness",
    "cyber defense", "cyber defence", "threat detection", "biodefense", "biodefence",
    "cbrn", "itar", "export control", "defense contractor", "defence contractor",
    "earth observation", "satellite imagery",
]

DEFENSE_PATTERNS = [
    (kw, re.compile(r"(?<!\w)" + re.escape(kw) + r"(?!\w)", re.IGNORECASE))
    for kw in DEFENSE_KEYWORDS
]

# Skip socials, cookie tools, news outlets, docs, etc.
JUNK_DOMAINS = {
    "linkedin.com", "twitter.com", "x.com", "instagram.com", "facebook.com",
    "youtube.com", "youtu.be", "vimeo.com", "tiktok.com", "medium.com",
    "substack.com", "crunchbase.com", "pitchbook.com", "angellist.com",
    "wellfound.com", "techcrunch.com", "bloomberg.com", "forbes.com",
    "reuters.com", "ft.com", "wsj.com", "google.com", "goo.gl", "apple.com",
    "microsoft.com", "notion.so", "notion.site", "airtable.com", "typeform.com",
    "calendly.com", "hubspot.com", "mailchimp.com", "cookiebot.com",
    "onetrust.com", "cookieyes.com", "webflow.com", "squarespace.com",
    "wix.com", "wordpress.org", "wordpress.com", "cloudflare.com", "github.com",
    "gov.uk", "sec.gov", "europa.eu", "nato.int", "spotify.com", "threads.net",
    "bsky.app", "t.co", "bit.ly", "mailto", "webflow.io", "fonts.googleapis.com",
    "googletagmanager.com", "gravatar.com", "w3.org", "schema.org", "sentry.io",
    "amazonaws.com", "zoom.us", "youtu.be", "calendly.com", "linktr.ee",
    "greenhouse.io", "lever.co", "ashbyhq.com", "workable.com", "breezy.hr",
    "smartrecruiters.com", "bamboohr.com", "icims.com", "myworkdayjobs.com",
}

JUNK_EMAIL_DOMAINS = {
    "example.com", "domain.com", "email.com", "test.com", "company.com",
    "yourdomain.com", "sentry.io", "sentry-next.wixpress.com", "wixpress.com",
    "wix.com", "cloudflare.com", "wordpress.org", "wordpress.com",
    "squarespace.com", "webflow.com", "hubspot.com", "mailchimp.com",
    "googleapis.com", "w3.org", "schema.org", "gravatar.com",
    "ingest.sentry.io", "ingest.us.sentry.io", "ingest.de.sentry.io",
}

PREFERRED_EMAIL_PREFIXES = (
    "contact", "info", "hello", "sales", "hi", "partners", "partnerships",
    "team", "founders", "enquiries", "inquiries", "business", "bd",
)
LOW_PRIORITY_EMAIL_PREFIXES = (
    "privacy", "dpo", "legal", "gdpr", "compliance", "careers", "jobs",
    "hr", "recruiting", "talent", "noreply", "no-reply", "donotreply",
)

EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")

# Internal startup pages to check for contact emails and defense context
STARTUP_SUBPAGE_KEYWORDS = (
    "contact", "about", "company", "impressum", "imprint", "legal",
    "privacy", "press", "media", "security", "defense", "defence",
)

SKIP_PATH_WORDS = (
    "/privacy", "/terms", "/cookie", "/legal", "/disclaimer", "/news",
    "/blog", "/insights", "/articles", "/press", "/team", "/people",
    "/about", "/contact", "/careers", "/jobs", "/events", "/category/",
    "/tag/", "/author/", "/wp-content/", "/cdn-cgi/",
)

SKIP_EXTENSIONS = (
    ".pdf", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp",
    ".mp4", ".zip", ".xml", ".json", ".css", ".js",
)

BAD_EMAIL_TLDS = (
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js",
    ".woff", ".woff2", ".ico", ".mp4", ".pdf",
)

TWO_PART_TLDS = {"co.uk", "org.uk", "gov.uk", "ac.uk", "com.au", "co.nz", "co.jp", "co.il"}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
}

MAX_SUBPAGES_PER_VC = 60       # Bump this up once you're happy with test runs
MAX_STARTUP_SUBPAGES = 3       # Extra pages to visit per startup (e.g. /contact, /about)
DELAY_SECONDS = 0.5            # Keep it polite so sites don't rate-limit you

CSV_FIELDS = [
    "startup_domain",
    "website",
    "link_text",
    "found_on_vc",
    "source_page",
    "is_defense",
    "defense_keywords",
    "emails",
    "email_source",
]


def load_sites(sites_file: Path) -> list[str]:
    if not sites_file.exists():
        raise FileNotFoundError(
            f"Sites file not found: {sites_file}. Create it with one VC portfolio URL per line."
        )
    sites: list[str] = []
    seen: set[str] = set()
    for raw_line in sites_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        if not line.startswith(("http://", "https://")):
            line = "https://" + line
        parsed = urlparse(line)
        if not parsed.netloc or "." not in parsed.netloc:
            print(f"    ! Skipping invalid URL in {sites_file.name}: {raw_line.strip()}")
            continue
        if line not in seen:
            seen.add(line)
            sites.append(line)
    return sites


def root_domain(url_or_host: str) -> str:
    host = urlparse(url_or_host).netloc if "://" in url_or_host else url_or_host
    host = host.lower().split(":")[0].strip(".")
    if host.startswith("www."):
        host = host[4:]
    parts = host.split(".")
    if len(parts) >= 3 and ".".join(parts[-2:]) in TWO_PART_TLDS:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


def is_junk_domain(domain: str, vc_domain: str) -> bool:
    if not domain or "." not in domain or domain == vc_domain:
        return True
    return any(domain == bad or domain.endswith("." + bad) for bad in JUNK_DOMAINS)


def clean_url(base_url: str, href: str) -> str | None:
    if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
        return None
    full, _ = urldefrag(urljoin(base_url, href.strip()))
    parsed = urlparse(full)
    if parsed.scheme not in ("http", "https"):
        return None
    if parsed.path.lower().endswith(SKIP_EXTENSIONS):
        return None
    return full


def get_soup(
    session: requests.Session,
    url: str,
    strip_chrome: bool = True,
    timeout: int = 15,
) -> tuple[BeautifulSoup | None, str]:
    try:
        r = session.get(url, headers=HEADERS, timeout=timeout, allow_redirects=True)
        if r.status_code != 200:
            return None, f"HTTP {r.status_code}"
        ctype = r.headers.get("Content-Type", "").lower()
        if "html" not in ctype:
            return None, f"non-HTML ({ctype.split(';')[0] or 'unknown'})"
        soup = BeautifulSoup(r.text, "html.parser")
        # Drop nav/header/footer on VC pages so we don't scoop up VC socials & policy links
        if strip_chrome:
            for tag in soup.select("header, nav, footer"):
                tag.decompose()
        return soup, ""
    except requests.exceptions.SSLError:
        return None, "SSL/TLS error (older OpenSSL/LibreSSL)"
    except requests.exceptions.Timeout:
        return None, "timeout"
    except requests.RequestException as exc:
        return None, type(exc).__name__


def looks_like_card_subpage(url: str, base_url: str, vc_domain: str) -> bool:
    p = urlparse(url)
    base_p = urlparse(base_url)
    if root_domain(p.netloc) != vc_domain:
        return False
    path = p.path.rstrip("/")
    base_path = base_p.path.rstrip("/")
    if not path or path == base_path:
        return False
    if any(w in path.lower() for w in SKIP_PATH_WORDS):
        return False
    # Match subpages under the portfolio path (e.g. /portfolio/arx-robotics)
    if base_path and base_path != "/":
        return path.startswith(base_path + "/") and path.count("/") == base_path.count("/") + 1
    # For homepages like shieldcap.com/, match obvious company profile paths
    return any(
        path.startswith(prefix)
        for prefix in ("/portfolio/", "/company/", "/companies/", "/investment/", "/investments/")
    )


def extract_outbound(soup: BeautifulSoup, page_url: str, vc_domain: str) -> list[tuple[str, str, str]]:
    found = []
    for a in soup.find_all("a", href=True):
        full = clean_url(page_url, a["href"])
        if not full:
            continue
        dom = root_domain(full)
        if is_junk_domain(dom, vc_domain):
            continue
        text = " ".join(a.get_text(" ", strip=True).split())[:80]
        found.append((dom, f"{urlparse(full).scheme}://{urlparse(full).netloc}", text))
    return found


def is_valid_email(email: str) -> bool:
    email = email.strip().strip(".,;:()[]<>\"'").lower()
    if "@" not in email or ".." in email or len(email) > 100:
        return False
    local, _, domain = email.partition("@")
    if not local or not domain or "." not in domain:
        return False
    if domain.endswith(BAD_EMAIL_TLDS):
        return False
    if any(domain == bad or domain.endswith("." + bad) for bad in JUNK_EMAIL_DOMAINS):
        return False
    return True


def email_sort_key(email: str, startup_dom: str) -> tuple[int, int, str]:
    local, _, domain = email.partition("@")
    same_domain = 0 if root_domain(domain) == startup_dom else 1
    if local in PREFERRED_EMAIL_PREFIXES:
        prefix_rank = 0
    elif any(local.startswith(p) for p in LOW_PRIORITY_EMAIL_PREFIXES):
        prefix_rank = 2
    else:
        prefix_rank = 1
    return (same_domain, prefix_rank, email)


def extract_emails(soup: BeautifulSoup) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()

    def add(candidate: str) -> None:
        cleaned = candidate.strip().strip(".,;:()[]<>\"'").lower()
        if cleaned not in seen and is_valid_email(cleaned):
            seen.add(cleaned)
            found.append(cleaned)

    # 1. mailto: links (highest signal)
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.lower().startswith("mailto:"):
            raw = unquote(href[7:].split("?", 1)[0])
            for part in re.split(r"[,;\s]+", raw):
                add(part)

    # 2. Visible page text regex
    text = soup.get_text(" ", strip=True)
    for match in EMAIL_RE.findall(text):
        add(match)

    return found


def extract_page_text(soup: BeautifulSoup) -> str:
    parts: list[str] = []
    if soup.title and soup.title.string:
        parts.append(soup.title.string)
    for meta in soup.find_all("meta"):
        name = (meta.get("name") or meta.get("property") or "").lower()
        if name in ("description", "og:description", "og:title", "keywords"):
            content = meta.get("content")
            if content:
                parts.append(content)
    # Remove script/style noise before reading visible copy
    clone_text = BeautifulSoup(str(soup), "html.parser")
    for tag in clone_text.select("script, style, noscript"):
        tag.decompose()
    parts.append(clone_text.get_text(" ", strip=True))
    return " ".join(parts)


def match_defense_keywords(text: str) -> list[str]:
    matched = []
    for kw, pattern in DEFENSE_PATTERNS:
        if pattern.search(text):
            matched.append(kw)
    return matched


def find_startup_subpages(soup: BeautifulSoup, base_url: str, startup_dom: str) -> list[str]:
    candidates: list[tuple[int, str]] = []
    seen: set[str] = {base_url.rstrip("/")}

    # Priority order: contact first for emails, then about/defense/company, then legal/imprint
    for a in soup.find_all("a", href=True):
        full = clean_url(base_url, a["href"])
        if not full:
            continue
        parsed = urlparse(full)
        if root_domain(parsed.netloc) != startup_dom:
            continue
        normalized = full.rstrip("/")
        if normalized in seen:
            continue
        path_lower = parsed.path.lower()
        text_lower = a.get_text(" ", strip=True).lower()
        score = None
        for idx, kw in enumerate(STARTUP_SUBPAGE_KEYWORDS):
            if kw in path_lower or kw in text_lower:
                score = idx
                break
        if score is not None and path_lower.count("/") <= 3:
            seen.add(normalized)
            candidates.append((score, full))

    candidates.sort(key=lambda item: item[0])
    return [url for _, url in candidates[:MAX_STARTUP_SUBPAGES]]


def enrich_startup(session: requests.Session, row: dict) -> None:
    website = row["website"]
    startup_dom = row["startup_domain"]
    print(f"    -> Checking startup site: {website} ...")

    soup, err = get_soup(session, website, strip_chrome=False, timeout=10)
    if not soup:
        print(f"       ! Could not fetch startup site ({err})")
        row["is_defense"] = "unknown"
        row["defense_keywords"] = ""
        row["emails"] = ""
        row["email_source"] = ""
        return

    all_text_parts = [extract_page_text(soup)]
    emails: list[str] = []
    email_sources: dict[str, str] = {}

    for em in extract_emails(soup):
        if em not in email_sources:
            emails.append(em)
            email_sources[em] = website

    subpages = find_startup_subpages(soup, website, startup_dom)
    for sub_url in subpages:
        time.sleep(DELAY_SECONDS)
        sub_soup, _ = get_soup(session, sub_url, strip_chrome=False, timeout=10)
        if not sub_soup:
            continue
        all_text_parts.append(extract_page_text(sub_soup))
        for em in extract_emails(sub_soup):
            if em not in email_sources:
                emails.append(em)
                email_sources[em] = sub_url

    # Put same-domain outreach emails (info@, contact@, hello@, sales@) first
    emails.sort(key=lambda em: email_sort_key(em, startup_dom))

    combined_text = " ".join(all_text_parts)
    matched = match_defense_keywords(combined_text)

    row["is_defense"] = "yes" if matched else "no"
    row["defense_keywords"] = "; ".join(matched)
    row["emails"] = "; ".join(emails)
    row["email_source"] = email_sources[emails[0]] if emails else ""

    status = f"defense ({len(matched)} kw)" if matched else "non-defense"
    email_note = f"{len(emails)} email(s)" if emails else "no email found"
    print(f"       {status} | {email_note}")


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Simple defense startup website scraper (zero AI).")
    parser.add_argument(
        "--sites-file",
        type=Path,
        default=DEFAULT_SITES_FILE,
        help="Path to plain-text file with one VC portfolio URL per line (default: vc_sites.txt).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Folder to write output CSV files into (default: data/).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Stop after collecting this many unique startup domains (useful for test runs).",
    )
    args = parser.parse_args()

    sites = load_sites(args.sites_file)
    print(f"Loaded {len(sites)} VC portfolio URL(s) from {args.sites_file}")

    session = requests.Session()
    results: dict[str, dict] = {}
    empty_sites: list[tuple[str, str]] = []

    def reached_limit() -> bool:
        return args.limit is not None and len(results) >= args.limit

    for site in sites:
        if reached_limit():
            break

        vc_dom = root_domain(site)
        print(f"\n[*] Scraping {site} ...")
        soup, err = get_soup(session, site, strip_chrome=True)
        if not soup:
            print(f"    ! Failed to fetch ({err})")
            empty_sites.append((site, err))
            continue

        before_count = len(results)
        for dom, homepage, text in extract_outbound(soup, site, vc_dom):
            if reached_limit():
                break
            results.setdefault(dom, {
                "startup_domain": dom,
                "website": homepage,
                "link_text": text,
                "found_on_vc": vc_dom,
                "source_page": site,
            })

        # Hop 1 level into internal company profile cards (e.g. /portfolio/company-x)
        subpages = []
        seen_sub = set()
        if not reached_limit():
            for a in soup.find_all("a", href=True):
                full = clean_url(site, a["href"])
                if full and full not in seen_sub and looks_like_card_subpage(full, site, vc_dom):
                    seen_sub.add(full)
                    subpages.append(full)

        if subpages:
            print(f"    -> Checking up to {min(len(subpages), MAX_SUBPAGES_PER_VC)} company card pages...")
        for sub_url in subpages[:MAX_SUBPAGES_PER_VC]:
            if reached_limit():
                break
            time.sleep(DELAY_SECONDS)
            sub_soup, _ = get_soup(session, sub_url, strip_chrome=True)
            if not sub_soup:
                continue
            for dom, homepage, text in extract_outbound(sub_soup, sub_url, vc_dom):
                if reached_limit():
                    break
                results.setdefault(dom, {
                    "startup_domain": dom,
                    "website": homepage,
                    "link_text": text,
                    "found_on_vc": vc_dom,
                    "source_page": sub_url,
                })

        added = len(results) - before_count
        print(f"    + Added {added} new startup domains")
        if added == 0:
            empty_sites.append((site, "0 links (likely JS-rendered or no outbound links)"))
        if not reached_limit():
            time.sleep(DELAY_SECONDS)

    # Visit each startup's own website to match defense keywords and extract emails
    print(f"\n[*] Visiting {len(results)} startup websites for defense check & emails...")
    for idx, row in enumerate(results.values(), start=1):
        print(f"[{idx}/{len(results)}]", end="")
        enrich_startup(session, row)
        time.sleep(DELAY_SECONDS)

    sorted_rows = sorted(results.values(), key=lambda r: (r["found_on_vc"], r["startup_domain"]))
    defense_rows = [r for r in sorted_rows if r["is_defense"] == "yes"]

    all_csv = args.output_dir / "startups.csv"
    defense_csv = args.output_dir / "defense_startups.csv"
    write_csv(all_csv, sorted_rows)
    write_csv(defense_csv, defense_rows)

    with_email = sum(1 for r in defense_rows if r["emails"])
    print(f"\nDone! Saved {len(sorted_rows)} total startups to {all_csv}")
    print(f"      Saved {len(defense_rows)} defense startups to {defense_csv} ({with_email} with email)")
    if empty_sites:
        print("\nSites that returned 0 links:")
        for s, reason in empty_sites:
            print(f"  - {s} ({reason})")


if __name__ == "__main__":
    main()
