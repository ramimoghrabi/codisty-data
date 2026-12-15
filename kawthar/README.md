> **Moved (December 15, 2026).** The library is now built on Rayati's own server from the Kawthar repo (`Studio/library`).
> The builder and seed files here are no longer run. `.github/workflows/kawthar.yml` only copies the finished files to
> `public/kawthar`, for app versions up to 1.0 (101).

# Kawthar — living library

Data for the Kawthar app's Listen tab: latmiyat, nauha, majalis, lectures,
recited duas and live shrine streams, gathered automatically.

- `sources.json` — verified official YouTube channels, podcast feeds and
  licensed Internet Archive items (seeded from `Kawthar/Tools/data/make_sources.py`).
- `classify.json` — keyword rules that tag items (kind, occasion, which dua).
- `build_feed.py` — runs every 3 hours (`.github/workflows/kawthar.yml`):
  reads the sources, accumulates `catalog.json`, tags, checks which shrines
  are live, applies the editors' decisions from Kawthar Studio
  (`<KAWTHAR_SITE>/studio/api/overrides.json` and `sources.json`; the site is set in `.github/workflows/kawthar.yml`), and
  writes `public/kawthar/feed.json` (the app) and `public/kawthar/catalog.json`
  (the Studio). Mondays it also searches Apple Podcasts for new Shia shows,
  which wait in the Studio for approval.

Nothing is re-hosted: videos play in YouTube's embedded player from the
official channel, audio streams from its original host. Titles naming
political figures or parties are held for an editor.
