import hashlib
import os
from datetime import datetime

from apify_client import ApifyClient

_LINKEDIN_ACTOR = "curious_coder/linkedin-jobs-scraper"
_INDEED_ACTOR = "misceres/indeed-scraper"


def _make_external_id(source: str, title: str, company: str) -> str:
    raw = f"{source}:{title.lower().strip()}:{company.lower().strip()}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def _scrape_linkedin(client: ApifyClient, keywords: str, location: str, limit: int) -> list[dict]:
    run = client.actor(_LINKEDIN_ACTOR).call(
        run_input={
            "searchQueries": [keywords],
            "location": location,
            "maxResults": limit,
        }
    )
    items = []
    for item in client.dataset(run["defaultDatasetId"]).iterate_items():
        title = item.get("title") or item.get("positionName", "")
        company = item.get("company") or item.get("companyName", "")
        if not title or not company:
            continue
        items.append(
            {
                "source": "linkedin",
                "external_id": _make_external_id("linkedin", title, company),
                "title": title,
                "company": company,
                "location": item.get("location", ""),
                "description": item.get("description") or item.get("jobDescription", ""),
                "url": item.get("jobUrl") or item.get("url", ""),
                "scraped_at": datetime.utcnow(),
            }
        )
    return items


def _scrape_indeed(client: ApifyClient, keywords: str, location: str, limit: int) -> list[dict]:
    run = client.actor(_INDEED_ACTOR).call(
        run_input={
            "position": keywords,
            "country": "US",
            "location": location,
            "maxItems": limit,
        }
    )
    items = []
    for item in client.dataset(run["defaultDatasetId"]).iterate_items():
        title = item.get("positionName") or item.get("title", "")
        company = item.get("company", "")
        if not title or not company:
            continue
        items.append(
            {
                "source": "indeed",
                "external_id": _make_external_id("indeed", title, company),
                "title": title,
                "company": company,
                "location": item.get("location", ""),
                "description": item.get("description", ""),
                "url": item.get("url") or item.get("jobUrl", ""),
                "scraped_at": datetime.utcnow(),
            }
        )
    return items


def _deduplicate(jobs: list[dict]) -> list[dict]:
    seen: set[str] = set()
    unique = []
    for job in jobs:
        if job["external_id"] not in seen:
            seen.add(job["external_id"])
            unique.append(job)
    return unique


def scrape_jobs(
    keywords: str,
    location: str = "Remote",
    limit: int = 50,
    sources: list[str] | None = None,
) -> list[dict]:
    token = os.environ.get("APIFY_API_TOKEN")
    if not token:
        raise EnvironmentError("APIFY_API_TOKEN environment variable is not set.")

    if sources is None:
        sources = ["linkedin", "indeed"]

    client = ApifyClient(token)
    per_source = max(limit // len(sources), 10)

    all_jobs: list[dict] = []
    if "linkedin" in sources:
        try:
            all_jobs.extend(_scrape_linkedin(client, keywords, location, per_source))
        except Exception as e:
            print(f"[scraper] LinkedIn scrape failed: {e}")

    if "indeed" in sources:
        try:
            all_jobs.extend(_scrape_indeed(client, keywords, location, per_source))
        except Exception as e:
            print(f"[scraper] Indeed scrape failed: {e}")

    return _deduplicate(all_jobs)[:limit]
