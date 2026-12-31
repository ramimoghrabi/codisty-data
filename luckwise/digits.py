"""Digit games (La Libanaise des Jeux: Yawmiyeh and Zeed).

These aren't "pick 6 of 42" games: each draw is one or more strings of
digits 0-9, and order matters. They are published apart from the lotto games
so app versions and widgets that don't know them never see them:

  index.json   "digits": [{"id", "name", "draws", "latest", "updated", "spec"}]
  latest.json  "digits": {"<id>": {"date", "draw", "groups", "prizes"?}}
  <id>.json    {"id", "kind": "digits", "updated",
                "draws": [["2026-12-31", 1702, [[5,3,7],[1,5,5,2],[1,1,9,4,6]]], ...]}

Each game keeps every draw fetched so far and only asks LLDJ for new ones,
by draw number (<id>.state.json holds the last one).
"""
import html as htmllib
import json
import os
import re
import sys
import time
import urllib.request

PAGE = "https://www.lldj.com/en/LatestResults/{game}?draw={n}"
UA = {"User-Agent": "Mozilla/5.0 (Luckwise results)"}


def _text(game, n, ctx):
    for attempt in range(3):
        try:
            req = urllib.request.Request(PAGE.format(game=game, n=n), headers=UA)
            with urllib.request.urlopen(req, timeout=40, context=ctx) as r:
                h = r.read().decode("utf-8", "ignore")
            break
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2 + attempt * 3)
    h = re.sub(r"(?s)<(script|style).*?</\1>", "", h)
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", h)))


def _iso(dmy):
    dd, mm, yy = dmy.split("/")
    return f"{yy}-{mm}-{dd}"


def _num(s):
    return int(s.replace(",", ""))


def yawmiyeh_draw(n, ctx):
    t = _text("Yawmiyeh", n, ctx)
    m = re.search(r"Results of Draw (\d+) On (\d\d/\d\d/\d{4}) watch the results ((?:\d ){12})", t)
    if not m or int(m.group(1)) != n:
        return None
    ds = [int(x) for x in m.group(3).split()]
    return [_iso(m.group(2)), n, [ds[0:3], ds[3:7], ds[7:12]]], None


def zeed_draw(n, ctx):
    t = _text("Zeed", n, ctx)
    m = re.search(r"Results of Draw (\d+) On (\d\d/\d\d/\d{4})(?: jackpot LBP ([\d,]+))? ((?:\d ){5})", t)
    if not m or int(m.group(1)) != n:
        return None
    ds = [int(x) for x in m.group(4).split()]
    prizes = {}
    # "1 99538 1,410,277,813 3 470,092,604": rank, number, total, winners, per ticket
    r1 = re.search(r"PRIZE / TICKET LBP 1 \d{5} ([\d,]+) (\d+) ([\d,]+)", t)
    if r1:
        prizes["winners"] = int(r1.group(2))
        if prizes["winners"]:
            prizes["5"] = _num(r1.group(3))
    if not prizes.get("winners") and m.group(3):
        prizes["5"] = _num(m.group(3))  # nobody won it: the jackpot rolls over
    ends = re.search(r"TICKET ENDING WITH NUMBER PRIZE / TICKET LBP (\d{4}) ([\d,]+) (\d{3}) ([\d,]+) (\d{2}) ([\d,]+)", t)
    if ends:
        prizes.update({"4": _num(ends.group(2)), "3": _num(ends.group(4)), "2": _num(ends.group(6))})
    return [_iso(m.group(2)), n, [ds]], (prizes or None)


FETCH = {"lb-yawmiyeh": yawmiyeh_draw, "lb-zeed": zeed_draw}


def update(gid, out, ctx):
    """Returns (draws, newest prizes or None, how many were new)."""
    state_path = os.path.join(out, f"{gid}.state.json")
    data_path = os.path.join(out, f"{gid}.json")
    state = json.load(open(state_path)) if os.path.exists(state_path) else {}
    draws = json.load(open(data_path))["draws"] if os.path.exists(data_path) else []
    last = state.get("last") or (draws[-1][1] if draws else 0)
    prizes = state.get("prizes")
    if not last:
        raise RuntimeError("no starting history: seed it first")
    new = 0
    n = last + 1
    while True:
        got = FETCH[gid](n, ctx)
        if got is None:
            break
        row, p = got
        draws.append(row)
        if p:
            prizes = p
        last = n
        new += 1
        n += 1
        time.sleep(0.5)
    if gid == "lb-zeed" and not prizes:  # fresh seed: read the newest draw's prize table
        got = FETCH[gid](last, ctx)
        if got and got[1]:
            prizes = got[1]
    json.dump({"last": last, **({"prizes": prizes} if prizes else {})}, open(state_path, "w"))
    return draws, prizes, new


def valid(spec, draws):
    sizes = [g["count"] for g in spec["groups"]]
    ok, bad = [], []
    for row in sorted(draws, key=lambda r: r[1]):
        day, n, groups = row
        if [len(g) for g in groups] == sizes and all(0 <= x <= 9 for g in groups for x in g) and re.match(r"\d{4}-\d\d-\d\d$", day):
            ok.append(row)
        else:
            bad.append(n)
    return ok, bad


def run(specs, out, now, index, latest_digits, ctx):
    """Updates every digit game; fills index["digits"] and latest_digits.
    Returns (changed, failed)."""
    by_id = {g["id"]: g for g in index.get("digits", [])}
    changed = failed = False
    for spec in specs:
        gid = spec["id"]
        try:
            raw, prizes, new = update(gid, out, ctx)
        except Exception as e:
            print(f"!! {gid}: source failed: {e}", file=sys.stderr)
            failed = True
            raw, prizes = None, None
        path = os.path.join(out, f"{gid}.json")
        if raw is not None:
            draws, bad = valid(spec, raw)
            if bad:
                print(f"-- {gid}: skipped {len(bad)} draws, e.g. {bad[:3]}", file=sys.stderr)
            if len(draws) < 50:
                print(f"!! {gid}: only {len(draws)} valid draws, not publishing", file=sys.stderr)
                failed = True
            elif new or not os.path.exists(path) or by_id.get(gid, {}).get("draws") != len(draws):
                with open(path, "w") as f:
                    json.dump({"id": gid, "kind": "digits", "updated": now, "draws": draws}, f, separators=(",", ":"))
                by_id[gid] = {"id": gid, "name": spec["name"], "draws": len(draws), "latest": draws[-1][0], "updated": now,
                              **({"attribution": spec["attribution"]} if spec.get("attribution") else {})}
                changed = True
                print(f"ok {gid}: {len(draws)} draws, {draws[0][0]} → {draws[-1][0]} ({new} new)")
            else:
                print(f"== {gid}: unchanged ({len(draws)} draws)")
        if gid in by_id and by_id[gid].get("spec") != spec:
            by_id[gid]["spec"] = spec
            changed = True
        try:
            last = json.load(open(path))["draws"][-1]
            latest_digits[gid] = {"date": last[0], "draw": last[1], "groups": last[2],
                                  **({"prizes": prizes} if prizes and spec.get("game") == "zeed" else {})}
        except (OSError, ValueError, KeyError, IndexError):
            pass
    index["digits"] = sorted(by_id.values(), key=lambda g: g["id"])
    return changed, failed
