#!/usr/bin/env python3
"""Luckwise results pipeline.

Downloads each game's full draw history from its source, checks every draw
against the game's matrix eras, and writes one compact JSON file per game
plus an index:

  out/index.json             {"updated": ..., "games": [{"id", "name", "draws", "latest"}]}
  out/<game-id>.json         {"id", "updated", "draws": [["2026-12-28", [12,39,40,43,53], [18]], ...]}

Standard library only, so it runs anywhere (GitHub Actions, the server).
Usage:  python3 luckwise/build.py [--out DIR] [--only GAME_ID]
"""
import argparse
import csv
import io
import json
import sys
import urllib.request
from datetime import date, datetime, timezone

UA = {"User-Agent": "Luckwise-results-pipeline/1.0"}


def fetch(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8")


# ---------- eras (must match app/lib/engine/games.dart) ----------
def d(s):
    return date.fromisoformat(s)


GAMES = {
    "us-powerball": {
        "name": "Powerball",
        "eras": [("2009-01-07", "2012-01-14", 5, 59, 1, 39), ("2012-01-15", "2015-10-06", 5, 59, 1, 35), ("2015-10-07", None, 5, 69, 1, 26)],
    },
    "us-megamillions": {
        "name": "Mega Millions",
        "eras": [("2002-05-15", "2005-06-21", 5, 52, 1, 52), ("2005-06-22", "2013-10-18", 5, 56, 1, 46),
                 ("2013-10-19", "2017-10-27", 5, 75, 1, 15), ("2017-10-28", "2025-04-07", 5, 70, 1, 25),
                 ("2025-04-08", None, 5, 70, 1, 24)],
    },
    "eu-euromillions": {
        "name": "EuroMillions",
        "eras": [("2004-02-13", "2011-05-09", 5, 50, 2, 9), ("2011-05-10", "2016-09-23", 5, 50, 2, 11), ("2016-09-24", None, 5, 50, 2, 12)],
    },
    "de-6aus49": {
        "name": "Lotto 6aus49",
        "eras": [("1955-10-09", None, 6, 49, 0, 0)],
    },
    # UK bonus ball comes from the main pool and isn't picked: kept in the
    # data (bk=1, bn=main max) but the app treats it as not picked.
    "uk-lotto": {
        "name": "UK Lotto",
        "eras": [("1994-11-19", "2015-10-09", 6, 49, 1, 49), ("2015-10-10", "2026-06-09", 6, 59, 1, 59),
                 ("2026-06-10", None, 6, 59, 1, 59)],
        "attribution": "UK Lotto history: lotto-predictions.com (CC BY 4.0)",
    },
    "eu-eurojackpot": {
        "name": "Eurojackpot",
        "eras": [("2012-03-23", "2014-10-09", 5, 50, 2, 8), ("2014-10-10", "2022-03-24", 5, 50, 2, 10),
                 ("2022-03-25", None, 5, 50, 2, 12)],
        "attribution": "Eurojackpot history: lotto-predictions.com (CC BY 4.0)",
    },
    # Before July 2009 the six numbers came from six Lotto wheels, not one
    # urn, so that era is kept separate. SuperStar (picked, 1–90) is the
    # bonus from July 2009; the Jolly (from the main pool) isn't stored.
    "it-superenalotto": {
        "name": "SuperEnalotto",
        "eras": [("1997-12-03", "2009-06-30", 6, 90, 0, 0), ("2009-07-01", None, 6, 90, 1, 90)],
        "attribution": "SuperEnalotto history: La Scimmia Vince, Federico Di Luca (CC BY 4.0)",
    },
}


# ---------- sources ----------
def ny_open_data(dataset, bonus_col=None):
    text = fetch(f"https://data.ny.gov/resource/{dataset}.csv?$limit=50000&$order=draw_date")
    draws = []
    for row in csv.DictReader(io.StringIO(text)):
        nums = [int(x) for x in row["winning_numbers"].split()]
        day = row["draw_date"][:10]
        if bonus_col:
            draws.append((day, nums[:5], [int(row[bonus_col])]))
        else:
            draws.append((day, nums[:5], [nums[5]]))
    return draws


ARCHIVE = "https://raw.githubusercontent.com/daowa89/lottery-archive/main"


def lotto_archive(path, main_cols, bonus_cols):
    text = fetch(f"{ARCHIVE}/{path}/results.csv")
    draws = []
    for row in csv.DictReader(io.StringIO(text)):
        main = [int(row[c]) for c in main_cols]
        bonus = [int(row[c]) for c in bonus_cols if row.get(c, "").strip()]
        draws.append((row["date"][:10], main, bonus))
    return draws


LP = "https://raw.githubusercontent.com/lottopredictions/lottery-results/main/data"


def uk_lotto():
    text = fetch(f"{LP}/lotto-uk-results.csv")
    draws = []
    for row in csv.DictReader(io.StringIO(text)):
        day = row["draw_date"][:10]
        draws.append((day, [int(row[f"n{i}"]) for i in range(1, 7)], [int(row["bonus"])], 1))
        if row.get("round2_n1", "").strip():
            draws.append((day, [int(row[f"round2_n{i}"]) for i in range(1, 7)], [int(row["round2_bonus"])], 2))
    return draws


def eurojackpot():
    text = fetch(f"{LP}/eurojackpot-results.csv")
    return [(r["draw_date"][:10], [int(r[f"n{i}"]) for i in range(1, 6)], [int(r["euro1"]), int(r["euro2"])])
            for r in csv.DictReader(io.StringIO(text))]


def superenalotto():
    text = fetch("https://raw.githubusercontent.com/federicodiluca/la-scimmia-vince/main/data/superenalotto/draws.csv")
    draws = []
    for r in csv.DictReader(io.StringIO(text)):
        day = r["date"][:10]
        main = [int(r[f"n{i}"]) for i in range(1, 7)]
        star = r.get("superstar", "").strip()
        bonus = [int(star)] if star and day >= "2009-07-01" else []
        draws.append((day, main, bonus))
    return draws


SOURCES = {
    "uk-lotto": uk_lotto,
    "eu-eurojackpot": eurojackpot,
    "it-superenalotto": superenalotto,
    "us-powerball": lambda: ny_open_data("d6yy-54nr"),
    "us-megamillions": lambda: ny_open_data("5xaw-6ayf", "mega_ball"),
    "eu-euromillions": lambda: lotto_archive("eu/euromillions", ["n1", "n2", "n3", "n4", "n5"], ["s1", "s2"]),
    # Superzahl isn't a picked bonus ball; keep main numbers only.
    "de-6aus49": lambda: lotto_archive("de/lotto_6aus49", ["n1", "n2", "n3", "n4", "n5", "n6"], []),
}


# ---------- validation ----------
def era_for(game, day):
    for start, end, *_ in GAMES[game]["eras"]:
        if d(start) <= d(day) and (end is None or d(day) <= d(end)):
            return GAMES[game]["eras"][[e[0] for e in GAMES[game]["eras"]].index(start)]
    return None


def validate(game, draws):
    good, problems, seen = [], [], set()
    for row in draws:
        day, main, bonus = row[0], row[1], row[2]
        rnd = row[3] if len(row) > 3 else 1
        era = era_for(game, day)
        if era is None:
            problems.append(f"{day}: before the first known era")
            continue
        _, _, k, n, bk, bn = era
        main = sorted(main)
        if (day, rnd) in seen:
            problems.append(f"{day}: duplicate date")
            continue
        if len(main) != k or len(set(main)) != k or not all(1 <= x <= n for x in main):
            problems.append(f"{day}: main numbers {main} don't fit {k}/{n}")
            continue
        if bk and (len(bonus) != bk or not all(1 <= x <= bn for x in bonus)):
            problems.append(f"{day}: bonus {bonus} doesn't fit {bk}/{bn}")
            continue
        seen.add((day, rnd))
        out = [day, main, sorted(bonus) if bk > 1 else bonus]
        if rnd != 1:
            out.append(rnd)
        good.append(out)
    good.sort(key=lambda r: (r[0], r[3] if len(r) > 3 else 1))
    return good, problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="out")
    ap.add_argument("--only")
    args = ap.parse_args()

    import os
    os.makedirs(args.out, exist_ok=True)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    index_path = os.path.join(args.out, "index.json")
    index = {"games": []}
    if os.path.exists(index_path):
        index = json.load(open(index_path))
    by_id = {g["id"]: g for g in index.get("games", [])}
    failed = False
    changed = False

    for game, source in SOURCES.items():
        if args.only and game != args.only:
            continue
        try:
            raw = source()
        except Exception as e:  # keep the previous file if a source is down
            print(f"!! {game}: source failed: {e}", file=sys.stderr)
            failed = True
            continue
        draws, problems = validate(game, raw)
        if problems:
            print(f"-- {game}: skipped {len(problems)} draws, e.g. {problems[:3]}", file=sys.stderr)
        if len(draws) < 50:
            print(f"!! {game}: only {len(draws)} valid draws, not publishing", file=sys.stderr)
            failed = True
            continue
        path = os.path.join(args.out, f"{game}.json")
        if os.path.exists(path) and game in by_id:
            try:
                if json.load(open(path)).get("draws") == draws:
                    print(f"== {game}: unchanged ({len(draws)} draws)")
                    continue
            except ValueError:
                pass
        with open(path, "w") as f:
            json.dump({"id": game, "updated": now, "draws": draws}, f, separators=(",", ":"))
        by_id[game] = {"id": game, "name": GAMES[game]["name"], "draws": len(draws), "latest": draws[-1][0], "updated": now,
                       **({"attribution": GAMES[game]["attribution"]} if "attribution" in GAMES[game] else {})}
        changed = True
        print(f"ok {game}: {len(draws)} draws, {draws[0][0]} → {draws[-1][0]}")

    if changed or not os.path.exists(index_path):
        index = {"updated": now, "games": sorted(by_id.values(), key=lambda g: g["id"])}
        json.dump(index, open(index_path, "w"), indent=1)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
