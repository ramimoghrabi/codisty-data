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
    "default": "Tap for the full results.",
    "pt": "Toque para ver o resultado completo.",
    "es": "Toca para ver los resultados completos.",
    "it": "Tocca per i risultati completi.",
    "de": "Tippe für alle Ergebnisse.",
    "fr": "Touchez pour voir tous les résultats.",
    "ar": "اضغط لرؤية النتائج كاملة.",
}
# Devices with saved tickets waiting for this draw follow "tk.<game>" and get this version instead.
TITLE_TK = {
    "default": "{name}: did your tickets win?",
    "pt": "{name}: seus jogos ganharam?",
    "es": "{name}: ¿ganaron tus boletos?",
    "it": "{name}: le tue giocate hanno vinto?",
    "de": "{name}: Haben deine Tipps gewonnen?",
    "fr": "{name} : vos grilles ont-elles gagné ?",
    "ar": "{name}: هل ربحت بطاقاتك؟",
}
TAP_TK = {
    "default": "Tap to see how your tickets did.",
    "pt": "Toque para ver como foram seus jogos.",
    "es": "Toca para ver cómo les fue a tus boletos.",
    "it": "Tocca per vedere com'è andata.",
    "de": "Tippe, um deine Tipps zu sehen.",
    "fr": "Touchez pour voir le résultat de vos grilles.",
    "ar": "اضغط لترى نتيجة بطاقاتك.",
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
            for tickets in (True, False):
                body = alert(gid, name, spec, entry["date"], draw, rnd, tickets)
                sent += send(body, secret)
    print(f"{sent} new alert(s)")


def alert(gid, name, spec, date, draw, rnd, tickets):
    """Ticket holders ("tk.<game>") first; the general alert then skips them."""
    texts = {}
    for lang in TITLE:
        title = (TITLE_TK if tickets else TITLE)[lang].format(name=name) + (f" ({SECOND[lang]})" if rnd == 2 else "")
        texts[lang] = {"title": title, "body": line(spec, draw) + "\n" + (TAP_TK if tickets else TAP)[lang]}
    key = f"{gid}/{date}/{rnd}" + ("/tk" if tickets else "")
    body = {"key": key, "tag": f"tk.{gid}" if tickets else gid,
            "name": f"Results: {name} {date}" + (f" #{rnd}" if rnd > 1 else "") + (" (tickets)" if tickets else ""),
            "texts": texts, "url": f"luckwise://game/{gid}"}
    if not tickets:
        body["not_tag"] = f"tk.{gid}"
    return body


def send(body, secret):
    texts = body["texts"]
    if not secret:
        print("would send", body["key"], "·", texts["default"]["title"], "·", texts["default"]["body"].splitlines()[0])
        return 0
    req = urllib.request.Request(HUB, data=json.dumps(body).encode(), method="POST", headers={
        "Content-Type": "application/json", "X-Hub-App": APP, "X-Hub-Key": APP_KEY, "X-Hub-Secret": secret,
        "User-Agent": "luckwise-results"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            ans = json.load(r)
        print(body["key"], "→", "already sent" if ans.get("duplicate") else f"{ans.get('status')} to {ans.get('total')} devices")
        return 0 if ans.get("duplicate") else 1
    except Exception as e:  # one failed game never blocks the others
        print(f"!! {body['key']}: {e}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    main()
