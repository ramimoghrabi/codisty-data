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
import ssl
import csv
import io
import json
import os
import sys
import urllib.request
from datetime import date, datetime, timezone

UA = {"User-Agent": "Luckwise-results-pipeline/1.0"}


# Use certifi's CA list when present (the python.org macOS build ships without
# system roots); GitHub's runners fall back to the system store.
try:
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CTX = ssl.create_default_context()

def fetch(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60, context=SSL_CTX) as r:
        return r.read().decode("utf-8")


# ---------- eras (must match app/lib/engine/games.dart) ----------
def d(s):
    return date.fromisoformat(s)


# The catalogue lives in games.json (published to the app inside index.json).
_CATALOG = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "games.json")))
SPECS = {g["id"]: g for g in _CATALOG["games"]}
GAMES = {
    gid: {
        "name": g["name"],
        "eras": [(e["from"], e.get("to"), e["k"], e["n"], e.get("bk", 0), e.get("bn", 0)) for e in g["eras"]],
        **({"attribution": g["attribution"]} if g.get("attribution") else {}),
    }
    for gid, g in SPECS.items()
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


def ny_cols(dataset, main_col="winning_numbers", bonus_col=None, k=None):
    """A data.ny.gov game read by column name (main numbers, optional bonus column)."""
    text = fetch(f"https://data.ny.gov/resource/{dataset}.csv?$limit=50000&$order=draw_date")
    draws = []
    for row in csv.DictReader(io.StringIO(text)):
        if not row.get(main_col, "").strip():
            continue
        nums = [int(x) for x in row[main_col].split()]
        main = nums[:k] if k else nums
        bonus = [int(row[bonus_col])] if bonus_col and row.get(bonus_col, "").strip() else []
        draws.append((row["draw_date"][:10], main, bonus))
    return draws


def ny_take5():
    """Take 5: an evening draw since 1992 and a midday draw since July 2021 (midday is round 1 when both exist)."""
    text = fetch("https://data.ny.gov/resource/dg63-4siq.csv?$limit=50000&$order=draw_date")
    draws = []
    for row in csv.DictReader(io.StringIO(text)):
        day = row["draw_date"][:10]
        mid = row.get("midday_winning_numbers", "").strip()
        eve = row.get("evening_winning_numbers", "").strip()
        if mid:
            draws.append((day, [int(x) for x in mid.split()], [], 1))
        if eve:
            draws.append((day, [int(x) for x in eve.split()], [], 2 if mid else 1))
    return draws


VALORFINAL = "https://valorfinal.com.br/data/{}-historico.json"


def valorfinal(game, extra=None):
    """Brazil (Caixa) results from ValorFinal, CC BY 4.0. extra: 'bonus' (a list of numbers),
    'month' (one number), 'second' (Dupla Sena's second draw, as round 2), or None."""
    data = json.loads(fetch(VALORFINAL.format(game)))
    draws = []
    for c in data["concursos"]:
        day, main = c[1], c[2]
        rest = c[3] if len(c) > 3 else None
        if extra == "bonus":
            draws.append((day, main, list(rest or [])))
        elif extra == "month":
            draws.append((day, main, [int(rest)] if rest is not None else []))
        elif extra == "second":
            draws.append((day, main, [], 1))
            if rest:
                draws.append((day, list(rest), [], 2))
        else:
            draws.append((day, main, []))
    # Special draws (e.g. Quina de São João) can share a date with a regular
    # draw: number those as extra rounds instead of dropping them.
    seen, out = {}, []
    for row in draws:
        day, rnd = row[0], (row[3] if len(row) > 3 else 1)
        while (day, rnd) in seen:
            rnd += 1
        seen[(day, rnd)] = True
        out.append((row[0], row[1], row[2], rnd))
    return out


OUT = "out"
LLDJ = "https://www.lldj.com/en/LatestResults/Loto?draw={}"


def lldj_draw(n):
    """One Loto draw page -> (date, main, [bonus]) or None if it doesn't exist yet."""
    import re
    import time
    for attempt in range(3):
        try:
            req = urllib.request.Request(LLDJ.format(n), headers={"User-Agent": "Mozilla/5.0 (Luckwise results)"})
            with urllib.request.urlopen(req, timeout=40, context=SSL_CTX) as r:
                html = r.read().decode("utf-8", "ignore")
            break
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2 + attempt * 3)
    m = re.search(r"Draw\s+%d\s+On\s+(\d{2})/(\d{2})/(\d{4})" % n, html)
    if not m:
        return None
    day = f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    block = html[m.end():m.end() + 3000]
    balls = re.findall(r'<li class="(ball[^"]*)">\s*(\d+)\s*</li>', block)
    main = [int(v) for cls, v in balls if "extraball" not in cls]
    bonus = [int(v) for cls, v in balls if "extraball" in cls]
    return (day, main, bonus)


def fix_lldj_dates(draws):
    """A few LLDJ pages carry a mistyped date (day and month swapped, or a
    plain typo). Draw numbers are the true order, so a date that breaks the
    order while its two neighbours agree is repaired: first by swapping day
    and month, otherwise by moving it to the first Monday or Thursday after
    the previous draw."""
    from datetime import timedelta
    out = list(draws)
    for i in range(1, len(out)):
        prev = d(out[i - 1][0])
        cur = d(out[i][0])
        nxt = d(out[i + 1][0]) if i + 1 < len(out) else None
        if prev < cur and (nxt is None or cur < nxt):
            continue
        if nxt is not None and not prev < nxt:
            continue  # neighbours disagree too; the next step decides
        fixed = None
        try:
            sw = cur.replace(month=cur.day, day=cur.month)
            if prev < sw and (nxt is None or sw < nxt):
                fixed = sw
        except ValueError:
            pass
        if fixed is None:
            day = prev + timedelta(days=1)
            while day.weekday() not in (0, 3):
                day += timedelta(days=1)
            fixed = day if nxt is None or day < nxt else prev + timedelta(days=1)
        print(f"   lb-loto draw {i + 1}: date {cur} out of order, set to {fixed}", file=sys.stderr)
        out[i] = (fixed.isoformat(), out[i][1], out[i][2])
    return out


def lldj():
    """Incremental: keeps every draw fetched so far and only asks LLDJ for new ones."""
    import os
    from concurrent.futures import ThreadPoolExecutor
    state_path = os.path.join(OUT, "lb-loto.state.json")
    data_path = os.path.join(OUT, "lb-loto.json")
    last = json.load(open(state_path))["last"] if os.path.exists(state_path) else 0
    draws = [tuple(r[:3]) for r in json.load(open(data_path))["draws"]] if os.path.exists(data_path) and last else []
    n = last + 1
    while True:
        batch = list(range(n, n + 24))
        with ThreadPoolExecutor(4) as pool:
            got = list(pool.map(lldj_draw, batch))
        new = 0
        for num, row in zip(batch, got):
            if row is None:
                break
            draws.append(row)
            last = num
            new += 1
        if new < len(batch):
            break
        n += len(batch)
    draws = fix_lldj_dates(draws)
    json.dump({"last": last}, open(state_path, "w"))
    return draws


SOURCES = {
    "lb-loto": lldj,
    "uk-lotto": uk_lotto,
    "eu-eurojackpot": eurojackpot,
    "it-superenalotto": superenalotto,
    "us-powerball": lambda: ny_open_data("d6yy-54nr"),
    "us-megamillions": lambda: ny_open_data("5xaw-6ayf", "mega_ball"),
    "eu-euromillions": lambda: lotto_archive("eu/euromillions", ["n1", "n2", "n3", "n4", "n5"], ["s1", "s2"]),
    # Superzahl isn't a picked bonus ball; keep main numbers only.
    "de-6aus49": lambda: lotto_archive("de/lotto_6aus49", ["n1", "n2", "n3", "n4", "n5", "n6"], []),
    "us-millionaire": lambda: ny_cols("a4w9-a3tp", bonus_col="mill_ball"),
    "us-ny-lotto": lambda: ny_cols("6nbc-h7bj", bonus_col="bonus", k=6),
    "us-ny-take5": ny_take5,
    "br-megasena": lambda: valorfinal("megasena"),
    "br-lotofacil": lambda: valorfinal("lotofacil"),
    "br-quina": lambda: valorfinal("quina"),
    "br-duplasena": lambda: valorfinal("duplasena", "second"),
    "br-maismilionaria": lambda: valorfinal("maismilionaria", "bonus"),
    "br-diadesorte": lambda: valorfinal("diadesorte", "month"),
    "br-timemania": lambda: valorfinal("timemania"),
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
    global OUT
    OUT = args.out
    os.makedirs(args.out, exist_ok=True)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    index_path = os.path.join(args.out, "index.json")
    index = {"games": []}
    if os.path.exists(index_path):
        index = json.load(open(index_path))
    by_id = {g["id"]: g for g in index.get("games", [])}
    failed = False
    changed = False

    digit_ids = {g["id"] for g in _CATALOG.get("digits", [])}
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
        by_id[game]["spec"] = SPECS[game]
        changed = True
        print(f"ok {game}: {len(draws)} draws, {draws[0][0]} → {draws[-1][0]}")

    # Keep every published game's spec in step with games.json, so colour,
    # schedule or rule fixes reach the app without new draws.
    for gid, entry in by_id.items():
        if gid in SPECS and entry.get("spec") != SPECS[gid]:
            entry["spec"] = SPECS[gid]
            changed = True
    # Digit games (Yawmiyeh, Zeed) live in their own "digits" sections.
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import digits as digit_games
    latest_digits = {}
    specs = [g for g in _CATALOG.get("digits", []) if not args.only or g["id"] == args.only]
    if specs:
        dchanged, dfailed = digit_games.run(specs, args.out, now, index, latest_digits, SSL_CTX)
        changed, failed = changed or dchanged, failed or dfailed
    if changed or not os.path.exists(index_path):
        index = {"updated": now, "catalog": _CATALOG.get("version", 1), "games": sorted(by_id.values(), key=lambda g: g["id"]),
                 "digits": [g for g in index.get("digits", []) if g["id"] in digit_ids]}
        json.dump(index, open(index_path, "w"), indent=1)
    write_latest(args.out, by_id, now, latest_digits if specs else None)
    sys.exit(1 if failed else 0)


# Official LBP rate (Banque du Liban, unchanged since Feb 2024). Shown as an
# approximate dollar value next to the Loto Libanais jackpot.
LBP_PER_USD = 89500


def jackpots():
    """Next-draw jackpots we can show, by game id. Each source is optional: a
    failure just leaves that game without a figure this run."""
    out = {
        # Fixed top prize: $1 million a year for life (cash option $18 million).
        "us-millionaire": {"kind": "annuity", "amount": 1000000, "per": "year", "cash": 18000000, "currency": "USD"},
        # Take 5's top prize is shared among winners (pari-mutuel): no advertised jackpot.
        "us-ny-take5": {"kind": "parimutuel", "currency": "USD"},
    }
    try:
        from zoneinfo import ZoneInfo
        ny = json.loads(fetch("https://nylottery.ny.gov/nyl-api/games/all/draws"))["data"]
        for game, key in (("us-powerball", "powerball"), ("us-megamillions", "megamillions"), ("us-ny-lotto", "lotto")):
            draw = ny[key]["draws"][0]
            amount = draw.get("estimatedJackpot")
            if not amount:
                continue
            cash = (draw.get("jackpots") or [{}])[0].get("cashAmount")
            day = datetime.fromtimestamp(draw["drawTime"] / 1000, ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
            out[game] = {"kind": "estimated", "amount": int(amount), "currency": "USD", "draw": day,
                         **({"cash": int(cash)} if cash else {})}
    except Exception as e:
        print(f"-- jackpots: New York feed failed: {e}", file=sys.stderr)
    try:
        import re
        html = fetch("https://www.lldj.com/en/")
        m = re.search(r'Next Loto Estimated Jackpot</span>\s*<span class="jackpot">\s*LBP\s*([\d,]+)', html)
        if m:
            lbp = int(m.group(1).replace(",", ""))
            out["lb-loto"] = {"kind": "estimated", "amount": lbp, "currency": "LBP",
                              "usd": round(lbp / LBP_PER_USD), "rate": LBP_PER_USD}
    except Exception as e:
        print(f"-- jackpots: LLDJ failed: {e}", file=sys.stderr)
    return out


def write_latest(out, by_id, now, digits=None):
    """latest.json: every game's draws on its latest date (a few KB), for the
    Home Screen widgets and the result alerts. Rewritten only when it changes."""
    import os
    path = os.path.join(out, "latest.json")
    games = {}
    for gid in sorted(by_id):
        try:
            draws = json.load(open(os.path.join(out, f"{gid}.json")))["draws"]
        except (OSError, ValueError, KeyError):
            continue
        if not draws:
            continue
        day = draws[-1][0]
        rounds = [{"main": dr[1], "bonus": dr[2] if len(dr) > 2 else [], **({"round": dr[3]} if len(dr) > 3 else {})}
                  for dr in draws if dr[0] == day]
        games[gid] = {"date": day, "draws": rounds}
    old, old_digits = None, None
    if os.path.exists(path):
        try:
            prev = json.load(open(path))
            old, old_digits = prev.get("games"), prev.get("digits")
        except ValueError:
            pass
    # Games this run skipped (or --only left out) keep their last entries.
    digits = {**(old_digits or {}), **(digits or {})}
    jp = jackpots()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    for gid, g in games.items():
        if gid in jp:
            g["jackpot"] = jp[gid]
        else:
            # a source that failed this run: keep its last figure while that draw is still ahead
            prev = ((old or {}).get(gid) or {}).get("jackpot")
            if prev and prev.get("draw", "") >= today:
                g["jackpot"] = prev
    if old != games or (old_digits or {}) != digits:
        json.dump({"updated": now, "games": games, **({"digits": digits} if digits else {})}, open(path, "w"), separators=(",", ":"))


if __name__ == "__main__":
    main()
