#!/usr/bin/env python3
"""Build static site portfolio data from README.md and git history.

Extracts all portfolio entries via ``generate_feed.extract_portfolio_data``,
enriches each entry with ``addedAt`` (ISO-8601 timestamp) and ``addedOrder``
(chronological sequence index) derived from ``README.md`` git history, and
optionally fetches/caches Open Graph preview image URLs (``--fetch-og``).
"""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
import json
import os
import re
import ssl
import subprocess
import sys
import urllib.error
from urllib.parse import urljoin, urlparse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from generate_feed import extract_portfolio_data

_COMMIT_MARKER = "@@COMMIT "
_ADDED_LINE_RE = re.compile(r"^\+\s*-\s+\[([^\]]+)\]\(([^)]+)\)")
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
_OG_META_KEYS = (
    "og:image:secure_url",
    "og:image",
    "twitter:image",
    "twitter:image:src",
)


def _ssl_ctx():
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


class _OGMetaParser(HTMLParser):
    """Extract Open Graph / Twitter image meta tags from an HTML head."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.candidates = {}
        self.in_head_done = False

    def handle_starttag(self, tag, attrs):
        if self.in_head_done:
            return
        tag_lower = tag.lower()
        if tag_lower == "body":
            self.in_head_done = True
            return
        if tag_lower != "meta":
            return

        attr_map = {k.lower(): (v or "").strip() for k, v in attrs if k}
        key = (attr_map.get("property") or attr_map.get("name") or "").lower()
        content = attr_map.get("content", "")
        if key in _OG_META_KEYS and content and key not in self.candidates:
            self.candidates[key] = content

    def handle_endtag(self, tag):
        if tag.lower() == "head":
            self.in_head_done = True


def extract_og_image_from_html(html_text, base_url):
    """Parse HTML and return a validated absolute http(s) OG image URL or None."""
    parser = _OGMetaParser()
    try:
        parser.feed(html_text)
        parser.close()
    except Exception:
        pass

    for key in _OG_META_KEYS:
        raw = parser.candidates.get(key)
        if not raw:
            continue
        resolved = urljoin(base_url, raw.strip())
        parsed = urlparse(resolved)
        if parsed.scheme.lower() in ("http", "https") and parsed.netloc:
            return resolved
    return None


def fetch_og_image(url, timeout=6):
    """Fetch a portfolio page and return its resolved OG image URL or None."""
    req = urllib.request.Request(url, method="GET")
    req.add_header("User-Agent", _USER_AGENT)
    req.add_header("Accept", "text/html,application/xhtml+xml,*/*;q=0.8")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_ssl_ctx()) as resp:
            content_type = (resp.headers.get("Content-Type") or "").lower()
            if content_type and "html" not in content_type and "xml" not in content_type:
                return None
            final_url = resp.geturl() or url
            body = resp.read(65_536).decode("utf-8", errors="replace")
        return extract_og_image_from_html(body, final_url)
    except Exception:
        return None


def normalize_url(url, include_scheme=True):
    """Normalize a portfolio URL for stable matching across formatting edits."""
    cleaned = url.strip().rstrip("/")
    parsed = urlparse(cleaned)
    if not parsed.scheme or not parsed.netloc:
        return cleaned.lower()

    scheme = parsed.scheme.lower()
    netloc = parsed.netloc.lower()
    path = parsed.path.rstrip("/")
    query = f"?{parsed.query}" if parsed.query else ""
    if include_scheme:
        return f"{scheme}://{netloc}{path}{query}"
    return f"{netloc}{path}{query}"


def parse_git_history_stream(lines):
    """Parse ``git log --reverse --first-parent -m -U0 -p`` output.

    Returns ``(by_exact_url, by_schemeless_url, by_name)`` dictionaries mapping
    normalized keys to ``(added_at_iso, order_index)`` for the first commit in
    which each entry appeared.
    """
    by_exact_url = {}
    by_schemeless_url = {}
    by_name = {}

    current_date = None
    seq = 0

    for raw_line in lines:
        line = raw_line.rstrip("\r\n")
        if line.startswith(_COMMIT_MARKER):
            current_date = line[len(_COMMIT_MARKER):].strip()
            continue

        if current_date is None or not line.startswith("+") or line.startswith("+++"):
            continue

        match = _ADDED_LINE_RE.match(line)
        if not match:
            continue

        name = match.group(1).strip()
        url = match.group(2).strip()

        exact_key = normalize_url(url, include_scheme=True)
        schemeless_key = normalize_url(url, include_scheme=False)
        name_key = name.casefold()

        if exact_key not in by_exact_url:
            by_exact_url[exact_key] = (current_date, seq)
        if schemeless_key not in by_schemeless_url:
            by_schemeless_url[schemeless_key] = (current_date, seq)
        if name_key not in by_name:
            by_name[name_key] = (current_date, seq)

        seq += 1

    return by_exact_url, by_schemeless_url, by_name


def load_git_history_dates(readme_path="README.md", repo_root="."):
    """Collect first-seen commit timestamps for portfolio entries from git log."""
    cmd = [
        "git",
        "-C",
        repo_root,
        "log",
        "--reverse",
        "--first-parent",
        "-m",
        f"--format={_COMMIT_MARKER}%cI",
        "-U0",
        "-p",
        "--",
        readme_path,
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return {}, {}, {}

    return parse_git_history_stream(proc.stdout.splitlines())


def attach_dates(portfolios, history_maps, fallback_date=None):
    """Attach ``addedAt`` and ``addedOrder`` fields to extracted portfolios."""
    by_exact_url, by_schemeless_url, by_name = history_maps
    default_date = fallback_date or datetime.now(timezone.utc).isoformat()

    # Track names that appear multiple times in README so name fallback is only
    # used when a developer's name is unique and their URL changed.
    name_counts = {}
    for entry in portfolios:
        key = entry["name"].casefold()
        name_counts[key] = name_counts.get(key, 0) + 1

    enriched = []
    for idx, entry in enumerate(portfolios):
        exact_key = normalize_url(entry["url"], include_scheme=True)
        schemeless_key = normalize_url(entry["url"], include_scheme=False)
        name_key = entry["name"].casefold()

        hit = by_exact_url.get(exact_key) or by_schemeless_url.get(schemeless_key)
        if hit is None and name_counts.get(name_key, 0) == 1:
            hit = by_name.get(name_key)

        if hit is not None:
            added_at, added_order = hit
        else:
            added_at, added_order = default_date, idx

        item = {
            "name": entry["name"],
            "url": entry["url"],
            "addedAt": added_at,
            "addedOrder": added_order,
        }
        if "tagline" in entry:
            item["tagline"] = entry["tagline"]

        enriched.append(item)

    return enriched


def _is_cache_fresh(record, now, positive_ttl, negative_ttl):
    fetched_raw = record.get("fetchedAt")
    if not fetched_raw:
        return False
    try:
        fetched_dt = datetime.fromisoformat(fetched_raw)
        if fetched_dt.tzinfo is None:
            fetched_dt = fetched_dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return False
    ttl = positive_ttl if record.get("ogImage") else negative_ttl
    return (now - fetched_dt) < ttl


def load_og_cache(cache_path, seed_data_path=None):
    """Load cached OG image results, optionally seeding from existing data.json."""
    cache = {}
    if cache_path and os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                cache = loaded
        except (OSError, json.JSONDecodeError):
            cache = {}

    if not cache and seed_data_path and os.path.exists(seed_data_path):
        try:
            with open(seed_data_path, "r", encoding="utf-8") as f:
                seeded = json.load(f)
            seed_time = seeded.get("generatedAt") or datetime.now(timezone.utc).isoformat()
            for entry in seeded.get("portfolios", []):
                og_image = entry.get("ogImage")
                if og_image and entry.get("url"):
                    key = normalize_url(entry["url"], include_scheme=True)
                    cache[key] = {"ogImage": og_image, "fetchedAt": seed_time}
        except (OSError, json.JSONDecodeError):
            pass

    return cache


def enrich_og_images(
    portfolios,
    cache_path=".cache/og-cache.json",
    seed_data_path=None,
    concurrency=24,
    timeout=6,
    max_age_days=30,
    negative_max_age_days=7,
    refresh=False,
    fetcher=None,
):
    """Populate ``ogImage`` on portfolios using cache + concurrent HTTP fetching."""
    now = datetime.now(timezone.utc)
    positive_ttl = timedelta(days=max_age_days)
    negative_ttl = timedelta(days=negative_max_age_days)
    cache = {} if refresh else load_og_cache(cache_path, seed_data_path=seed_data_path)
    fetch_fn = fetcher or fetch_og_image

    to_fetch = {}
    for entry in portfolios:
        key = normalize_url(entry["url"], include_scheme=True)
        record = cache.get(key)
        if not record or not _is_cache_fresh(record, now, positive_ttl, negative_ttl):
            to_fetch[key] = entry["url"]

    if to_fetch:
        fetched_at = now.isoformat()
        with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
            futures = {
                pool.submit(fetch_fn, url, timeout): key
                for key, url in to_fetch.items()
            }
            for future in as_completed(futures):
                key = futures[future]
                try:
                    og_image = future.result()
                except Exception:
                    og_image = None
                cache[key] = {"ogImage": og_image, "fetchedAt": fetched_at}

    if cache_path:
        cache_dir = os.path.dirname(os.path.abspath(cache_path))
        os.makedirs(cache_dir, exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(cache, f, indent=2, ensure_ascii=False)

    preview_count = 0
    for entry in portfolios:
        key = normalize_url(entry["url"], include_scheme=True)
        og_image = (cache.get(key) or {}).get("ogImage")
        if og_image:
            entry["ogImage"] = og_image
            preview_count += 1

    return len(to_fetch), preview_count


def build_site_data(
    readme_path="README.md",
    output_path="site/data.json",
    repo_root=".",
    fetch_og=False,
    og_cache_path=".cache/og-cache.json",
    concurrency=24,
    timeout=6,
    refresh_og=False,
):
    """Read README.md + git history (and optionally OG tags) and write site JSON."""
    with open(readme_path, "r", encoding="utf-8") as f:
        lines = f.readlines()

    portfolios = extract_portfolio_data(lines)
    rel_readme = os.path.relpath(os.path.abspath(readme_path), os.path.abspath(repo_root))
    history_maps = load_git_history_dates(readme_path=rel_readme, repo_root=repo_root)
    enriched = attach_dates(portfolios, history_maps)

    if fetch_og:
        fetched_count, preview_count = enrich_og_images(
            enriched,
            cache_path=og_cache_path,
            seed_data_path=output_path,
            concurrency=concurrency,
            timeout=timeout,
            refresh=refresh_og,
        )
        print(
            f"OG metadata: fetched {fetched_count} URL(s); "
            f"{preview_count} of {len(enriched)} portfolios have preview images."
        )
    elif os.path.exists(output_path):
        # Preserve already-resolved ogImage values when rebuilding dates/entries without --fetch-og.
        existing_cache = load_og_cache(og_cache_path, seed_data_path=output_path)
        for entry in enriched:
            key = normalize_url(entry["url"], include_scheme=True)
            og_image = (existing_cache.get(key) or {}).get("ogImage")
            if og_image:
                entry["ogImage"] = og_image

    payload = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "count": len(enriched),
        "portfolios": enriched,
    }

    output_dir = os.path.dirname(os.path.abspath(output_path))
    os.makedirs(output_dir, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)

    return payload


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build static site data.json from README.md")
    parser.add_argument("--readme", default="README.md", help="Path to README.md")
    parser.add_argument("--output", default="site/data.json", help="Output JSON path")
    parser.add_argument("--repo-root", default=".", help="Git repository root")
    parser.add_argument("--fetch-og", action="store_true", help="Fetch and cache Open Graph preview images")
    parser.add_argument("--og-cache", default=".cache/og-cache.json", help="Path to OG image cache JSON")
    parser.add_argument("--concurrency", type=int, default=24, help="Concurrent HTTP workers for OG fetching")
    parser.add_argument("--timeout", type=int, default=6, help="Per-request timeout in seconds")
    parser.add_argument("--refresh-og", action="store_true", help="Ignore cached OG results and re-fetch all URLs")
    args = parser.parse_args(argv)

    payload = build_site_data(
        readme_path=args.readme,
        output_path=args.output,
        repo_root=args.repo_root,
        fetch_og=args.fetch_og,
        og_cache_path=args.og_cache,
        concurrency=args.concurrency,
        timeout=args.timeout,
        refresh_og=args.refresh_og,
    )
    print(f"Generated {args.output} with {payload['count']} portfolio entries.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
