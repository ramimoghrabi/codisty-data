#!/usr/bin/env python3
"""Luckwise result alerts: after a deploy, ask Codisty Hub to send "results
are in" to the devices that follow each game with a fresh draw.

Stateless and safe to re-run: each push has the key "<game>/<date>/<round>"
and the hub never sends one key twice. Only draws from today or yesterday
(UTC) are announced, so a backfill or a newly added game never pushes old
results. Needs LUCKWISE_HUB_SECRET; without it, it only prints what it
would send.
"""
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

HUB = os.environ.get("LUCKWISE_HUB_URL", "https://codisty.cloud/hub/api/v1/auto-push")
APP, APP_KEY = "luckwise", "lw_9Qe2vX7mKp4Rt8Zc1Ny6Hb3Js5Wd0Fg"   # app key ships in the app; not a secret
PUBLIC = sys.argv[1] if len(sys.argv) > 1 else "public/luckwise"

TITLE = {
    "default": "{name} results are in",
    "pt": "Saiu o resultado da {name}",
    "es": "Ya están los resultados de {name}",
    "it": "Ecco i numeri del {name}",
    "de": "{name}: die Zahlen sind da",
    "fr": "Les résultats du {name} sont là",
    "ar": "صدرت نتائج {name}",
}
TAP = {
    "default": "Tap to check your tickets.",
    "pt": "Toque para conferir seus jogos.",
    "es": "Toca para comprobar tus boletos.",
    "it": "Tocca per controllare le tue giocate.",
    "de": "Tippe, um deine Tipps zu prüfen.",
    "fr": "Touchez pour vérifier vos grilles.",
    "ar": "اضغط لتتحقق من بطاقاتك.",
}
SECOND = {"default": "2nd draw", "pt": "2º sorteio", "es": "2.º sorteo", "it": "2ª estrazione", "de": "2. Ziehung",
          "fr": "2e tirage", "ar": "السحب الثاني"}


def line(spec, draw):
    nums = " · ".join(str(n) for n in draw["main"])
    if draw.get("bonus"):
        era = spec["eras"][-1]
        label = spec.get("bonusName") or ("Bonus" if era.get("bonusFromMain") else "")
        nums += "  + " + (label + " " if label else "") + " · ".join(str(n) for n in draw["bonus"])
    return nums


def digit_line(spec, entry):
    """Yawmiyeh: "3: 5 3 7 · 4: 1 5 5 2 · 5: 1 1 9 4 6"; Zeed: "9 9 5 3 8"."""
    groups = entry["groups"]
    if len(groups) == 1:
        return " ".join(str(x) for x in groups[0])
    return " · ".join(f"{len(g)}: " + " ".join(str(x) for x in g) for g in groups)


def digit_alerts(latest_file, index_file, fresh, secret):
    """The same "results are in" push for the digit games (Yawmiyeh, Zeed)."""
    specs = {g["id"]: g for g in index_file.get("digits", [])}
    sent = 0
    for gid, entry in sorted((latest_file.get("digits") or {}).items()):
        if entry["date"] not in fresh or gid not in specs:
            continue
        name = specs[gid]["name"]
        texts = {lang: {"title": TITLE[lang].format(name=name), "body": digit_line(specs[gid].get("spec") or {}, entry) + "\n" + TAP[lang]}
                 for lang in TITLE}
        body = {"key": f"{gid}/{entry['date']}/1", "tag": gid, "name": f"Results: {name} {entry['date']}",
                "texts": texts, "url": f"luckwise://game/{gid}"}
        if not secret:
            print("would send", body["key"], "·", texts["default"]["body"].splitlines()[0])
            continue
        req = urllib.request.Request(HUB, data=json.dumps(body).encode(), method="POST", headers={
            "Content-Type": "application/json", "X-Hub-App": APP, "X-Hub-Key": APP_KEY, "X-Hub-Secret": secret,
            "User-Agent": "luckwise-results"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                ans = json.load(r)
            print(body["key"], "→", "already sent" if ans.get("duplicate") else f"{ans.get('status')} to {ans.get('total')} devices")
            sent += 0 if ans.get("duplicate") else 1
        except Exception as e:
            print(f"!! {body['key']}: {e}", file=sys.stderr)
    return sent


def main():
    latest = json.load(open(os.path.join(PUBLIC, "latest.json")))["games"]
    index = {g["id"]: g for g in json.load(open(os.path.join(PUBLIC, "index.json")))["games"]}
    today = datetime.now(timezone.utc).date()
    fresh = {today.isoformat(), (today - timedelta(days=1)).isoformat()}
    secret = os.environ.get("LUCKWISE_HUB_SECRET", "")
    sent = 0
    for gid, entry in sorted(latest.items()):
        if entry["date"] not in fresh or gid not in index:
            continue
        spec, name = index[gid].get("spec") or {}, index[gid]["name"]
        for draw in entry["draws"]:
            rnd = draw.get("round", 1)
            texts = {}
            for lang in TITLE:
                title = TITLE[lang].format(name=name) + (f" ({SECOND[lang]})" if rnd == 2 else "")
                texts[lang] = {"title": title, "body": line(spec, draw) + "\n" + TAP[lang]}
            body = {"key": f"{gid}/{entry['date']}/{rnd}", "tag": gid, "name": f"Results: {name} {entry['date']}" + (f" #{rnd}" if rnd > 1 else ""),
                    "texts": texts, "url": f"luckwise://game/{gid}"}
            if not secret:
                print("would send", body["key"], "·", texts["default"]["body"].splitlines()[0])
                continue
            req = urllib.request.Request(HUB, data=json.dumps(body).encode(), method="POST", headers={
                "Content-Type": "application/json", "X-Hub-App": APP, "X-Hub-Key": APP_KEY, "X-Hub-Secret": secret,
                "User-Agent": "luckwise-results"})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    ans = json.load(r)
                print(body["key"], "→", "already sent" if ans.get("duplicate") else f"{ans.get('status')} to {ans.get('total')} devices")
                sent += 0 if ans.get("duplicate") else 1
            except Exception as e:  # one failed game never blocks the others
                print(f"!! {body['key']}: {e}", file=sys.stderr)
    sent += digit_alerts(json.load(open(os.path.join(PUBLIC, "latest.json"))),
                         json.load(open(os.path.join(PUBLIC, "index.json"))), fresh, secret)
    print(f"{sent} new alert(s)")


if __name__ == "__main__":
    main()
