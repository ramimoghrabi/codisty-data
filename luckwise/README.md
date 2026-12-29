# Luckwise results

`build.py` downloads each game's full draw history, checks every draw against
the game's number-pool eras, and writes `public/luckwise/<game>.json` plus
`public/luckwise/index.json`. The Luckwise app downloads only the games whose
`updated` time changed.

- Runs every 3 hours from `.github/workflows/luckwise.yml`; a game is only
  rewritten when its draws actually changed.
- If a source is down, the previous file stays and the run is marked failed.
- Sources and their licences are listed in `GAMES` / `SOURCES`. CC BY sources
  carry an `attribution` line in `index.json` that the app must show.
- The eras must match `lib/engine/games.dart` in the app.

Run locally: `python3 luckwise/build.py --out public/luckwise`
