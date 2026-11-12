#!/usr/bin/env python3
"""Update recent solves, or export all favourites with --favourites."""

import argparse
import csv
import json
import re
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://logic-masters.de/Raetselportal/Benutzer/geloest.php"
FAVOURITES_URL = urljoin(BASE_URL, "favoriten.php")
PUZZLES_JSON = Path(__file__).parent.parent / "src" / "data" / "puzzles.json"
FAVOURITES_CSV = PUZZLES_JSON.with_name("favourites.csv")
PAGE_SIZE = 20
DELAY = 1.0

GERMAN_MONTHS = {
    1: "Januar", 2: "Februar", 3: "März", 4: "April",
    5: "Mai", 6: "Juni", 7: "Juli", 8: "August",
    9: "September", 10: "Oktober", 11: "November", 12: "Dezember",
}


def resolve_relative_date(raw):
    if raw == "Heute":
        d = date.today()
    elif raw == "Gestern":
        d = date.today() - timedelta(days=1)
    else:
        return raw
    return f"{d.day}. {GERMAN_MONTHS[d.month]} {d.year}"


def fetch_page(start=0, url=BASE_URL, username="pazqo"):
    params = {"name": username}
    if start:
        params["start"] = start
    resp = requests.get(url, params=params, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
    resp.raise_for_status()
    return resp.text


def parse_page(html, favourites=False):
    # The site omits closing table tags; html5lib repairs these before parsing.
    soup = BeautifulSoup(html, "html5lib")
    table = soup.find("table", class_="rp_raetselliste")
    if not table:
        raise ValueError("Puzzle table missing; refusing to treat this response as an empty list.")

    puzzles = []
    for row in table.find_all("tr"):
        cells = row.find_all("td")
        if len(cells) < 4:
            continue

        desc_cell = cells[1]
        puzzle_link_tag = desc_cell.find("a", href=re.compile(r"/Raetsel/zeigen\.php"))
        if not puzzle_link_tag:
            continue

        name = puzzle_link_tag.get_text(strip=True)
        link = urljoin(BASE_URL, puzzle_link_tag["href"])

        author_tag = desc_cell.find("a", href=re.compile(r"/Benutzer/allgemein\.php"))
        author = author_tag.get_text(strip=True) if author_tag else ""

        span = desc_cell.find("span")
        solve_date, solve_time = "", ""
        if span:
            text = span.get_text()
            m = re.search(r"gelöst\s+(?:am\s+)?(.+?),\s+(\d{2}:\d{2})\s+Uhr", text)
            if m:
                solve_date = resolve_relative_date(m.group(1))
                solve_time = m.group(2)

        solver_count = 0
        try:
            solver_count = int(cells[2].get_text(strip=True))
        except ValueError:
            pass

        rating_cell = cells[3]
        difficulty = "" if favourites else 0
        level_img = rating_cell.find("img", alt=re.compile(r"^\d+$"))
        if level_img:
            difficulty = int(level_img["alt"])

        rating_percent = "" if favourites else 0
        rating_span = rating_cell.find("span")
        if rating_span:
            m = re.search(r"(\d+)\s*%", rating_span.get_text())
            if m:
                rating_percent = int(m.group(1))

        puzzles.append({
            "name": name,
            "link": link,
            "author": author,
            "difficulty": difficulty,
            "solve_date": solve_date,
            "solve_time": solve_time,
            "solver_count": solver_count,
            "rating_percent": rating_percent,
        })
        if favourites:
            published_date, published_time = "", ""
            if span:
                match = re.search(r"\(am\s+(.+?),\s+(\d{2}:\d{2})\s+Uhr\)", span.get_text())
                if match:
                    raw_date = resolve_relative_date(match.group(1))
                    day, month, year = raw_date.split()
                    month_number = next(n for n, label in GERMAN_MONTHS.items() if label == month)
                    published_date = date(int(year), month_number, int(day.rstrip("."))).isoformat()
                    published_time = match.group(2)
            puzzle = puzzles[-1]
            del puzzle["solve_date"], puzzle["solve_time"]
            puzzle.update(
                puzzle_id=parse_qs(urlparse(link).query)["id"][0],
                published_date=published_date,
                published_time=published_time,
            )

    return puzzles


def export_favourites(output, username):
    puzzles, seen_links = [], set()
    start = 0
    while True:
        print(f"Fetching favourites (start={start})...")
        html = fetch_page(start, FAVOURITES_URL, username)
        page = parse_page(html, favourites=True)
        for puzzle in page:
            if puzzle["link"] in seen_links:
                raise ValueError("Repeated puzzle across pages; export aborted to avoid an incomplete CSV.")
            seen_links.add(puzzle["link"])
            puzzles.append(puzzle)

        soup = BeautifulSoup(html, "html5lib")
        next_starts = []
        for tag in soup.find_all("a", href=True):
            target = urlparse(urljoin(FAVOURITES_URL, tag["href"]))
            params = parse_qs(target.query)
            if target.path == urlparse(FAVOURITES_URL).path and params.get("name") == [username]:
                offset = int(params.get("start", ["0"])[0])
                if offset > start:
                    next_starts.append(offset)
        if not next_starts:
            break
        if not page:
            raise ValueError("Empty page with more pages available; export aborted.")
        start = min(next_starts)
        time.sleep(DELAY)

    fields = ["puzzle_id", "name", "author", "rating_percent", "difficulty",
              "solver_count", "published_date", "published_time", "link"]
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(puzzles)
    print(f"Exported {len(puzzles)} favourites to {output}.")


def scrape_new_solves(existing_links):
    new_puzzles = []
    seen_links = set()
    start = 0
    while True:
        print(f"Fetching page (start={start})...")
        html = fetch_page(start)
        page_puzzles = parse_page(html)
        if not page_puzzles:
            print("  No puzzles found on page, stopping.")
            break

        found_existing = False
        for p in page_puzzles:
            if p["link"] in existing_links:
                print(f"  Found existing puzzle: {p['name']} — stopping.")
                found_existing = True
                break
            if p["link"] in seen_links:
                continue
            seen_links.add(p["link"])
            new_puzzles.append(p)
            print(f"  + {p['name']}")

        if found_existing:
            break
        start += PAGE_SIZE
        time.sleep(DELAY)

    return new_puzzles


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--favourites", action="store_true", help="Export every favourite instead of updating solves")
    parser.add_argument("--output", type=Path, default=FAVOURITES_CSV, help="Favourites CSV path")
    parser.add_argument("--username", default="pazqo", help="Favourites username (default: pazqo)")
    args = parser.parse_args()
    if args.favourites:
        export_favourites(args.output, args.username)
        return

    existing = json.loads(PUZZLES_JSON.read_text(encoding="utf-8"))
    existing_links = {p["link"] for p in existing}
    print(f"Loaded {len(existing)} existing puzzles.")

    new_puzzles = scrape_new_solves(existing_links)
    if not new_puzzles:
        print("No new puzzles found.")
        return

    merged = new_puzzles + existing
    PUZZLES_JSON.write_text(
        json.dumps(merged, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"\nAdded {len(new_puzzles)} new puzzles. Total: {len(merged)}.")


if __name__ == "__main__":
    main()
