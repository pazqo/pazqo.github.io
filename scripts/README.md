# Logic Masters exports

Install the Python dependencies once:

```sh
python3 -m venv scripts/.venv
scripts/.venv/bin/pip install -r scripts/requirements.txt
```

Update recent solves in `src/data/puzzles.json`:

```sh
scripts/.venv/bin/python scripts/update-solves.py
```

Export all pages of pazqo's favourites to `src/data/favourites.csv`:

```sh
scripts/.venv/bin/python scripts/update-solves.py --favourites
```

Use `--username NAME` or `--output PATH` to customise the favourites export.
The CSV includes puzzle ID, name, author, rating percentage (0–100), difficulty
(1–5), solver count, publication date (`YYYY-MM-DD`), publication time, and link.
Dates and times describe publication, not when the puzzle was favourited, and
use the site's displayed timezone. Unavailable ratings and difficulties are
blank. The UTF-8 BOM helps spreadsheet applications recognise accented names.
Each export replaces the CSV only after every page has been fetched and parsed.
