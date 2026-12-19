# ct-tax-sale-watch

Daily scanner for Connecticut municipal tax sales (CGS § 12-157 auctions) around East Lyme,
with automatic first-pass due diligence and push alerts through [ntfy](https://ntfy.sh).

> Connecticut sells **redeemable deeds**, not lien certificates. After the auction the owner or a
> lienholder has 6 months to redeem by paying your bid plus statutory interest. If nobody redeems,
> you get the collector's deed. The scores here are a triage heuristic, not an appraisal or legal advice.

## What it does each morning

1. **Scrapes cttaxsales.com** (upcoming, postponed and recently completed auctions). Pullman & Comley
   posts notices there for the towns it represents, statewide.
2. **Watches town websites** in `config.yaml` (East Lyme, Old Lyme, Lyme, Waterford, Groton, Montville,
   New London, Salem, Stonington, North Stonington, Colchester, East Haddam) for new links mentioning a tax sale.
3. **Diffs against yesterday** and records each change in `data/events.jsonl`:
   new, sale date changed, postponed, removed (usually paid or bankruptcy), completed.
4. **Researches new in-area properties**:
   | Check | Source |
   |---|---|
   | Amount due, taxpayer, parties notified, surviving liens, deposit, deed volume/page | Notice PDF |
   | Assessed and appraised value, use, size, year built, last sale, assessor card link | data.ct.gov 2026 Parcel and CAMA Data |
   | Market value estimate (assessed ÷ town median sales ratio, last 3 years) | data.ct.gov Real Estate Sales |
   | Distance from East Lyme | US Census geocoder |
   | Flood zone / SFHA | FEMA National Flood Hazard Layer |
   | LLC/corp owner status (active, dissolved, forfeited) | CT Business Registry |
   | Flags: lender notified, federal/state interest, estate, owner-occupied, absentee, out-of-state, condo, mobile home, vacant land, multi-parcel, waterfront, recent sale | All of the above |
5. **Scores** each property 0-100 and labels it *Deed possible: research now*, *Watch*,
   *Likely redeemed (interest play)* or *Low priority*.
6. **Sends ntfy alerts**: new in-area properties (high priority above the score threshold),
   new town-site notices, date changes, removals, reminders 7 days and 1 day before a sale, and a
   warning if a source breaks two runs in a row.
7. **Commits** `data/` and `docs/index.html` (a filterable table you can publish with GitHub Pages).

The first run only records what already exists and sends one summary, so you don't get a flood of alerts.

## Setup

1. **Create the repo** and push this folder:
   ```bash
   cd ct-tax-sale-watch
   git init -b main && git add . && git commit -m "Initial commit"
   gh repo create ct-tax-sale-watch --public --source . --push   # or create it on github.com
   ```
2. **Topic**: it's set in `config.yaml` under `notify.topic`. To use a different one, edit that line,
   or add a `NTFY_TOPIC` repository secret (Settings → Secrets and variables → Actions), which takes
   precedence. `python -m taxsales new-topic` prints a random name if you want one.
3. Optional secrets: `NTFY_TOKEN` (and a `NTFY_SERVER` variable) if you self-host or reserve the topic;
   `SOCRATA_APP_TOKEN` if data.ct.gov ever rate-limits you.
4. **Subscribe on your phone**: install the ntfy app → + → enter the same topic → server `https://ntfy.sh`.
5. **Run it once by hand**: Actions → *Daily tax sale scan* → Run workflow. You should get the
   "Tax sale tracker is set up" push within a few minutes.
6. Optional: Settings → Pages → deploy from branch `main`, folder `/docs` to get the web table.

Settings → Actions → General → Workflow permissions must allow **Read and write** so the bot can commit.

## Public repo and privacy

With `privacy.store_personal_details: false` (the default), owner names, mailing addresses and
encumbrancer names are **never written to the repo**. They're used in memory for flags and appear only in
your private ntfy alerts. The committed data holds the address, sale details, amount due, value estimate,
flags and score, which mirrors what the towns already publish. Keep that setting off for a public repo.

Avoid publicizing the Pages table beyond your own use; these are people's homes. The notices also ask
bidders not to trespass or bother occupants.

## Customizing

- **Towns**: edit `alert_towns` and `alert_radius_miles` (default 25 miles) in `config.yaml`.
- **Town pages**: add `{town: X, url: ...}` under `sources.town_pages`. Any page that lists notices works.
- **Village names** (Mystic, Pawcatuck, Niantic, Uncasville, ...) map to towns via `village_aliases`.
- **Alerts for all of CT**: set `notify.outside_area: true` (low priority; also researches them).
- **Schedule**: edit the cron line in `.github/workflows/daily.yml`.

## Local use

```bash
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -q                     # offline tests with saved pages
python -m taxsales run --dry-run        # real scan, alerts printed instead of sent
python -m taxsales test-notify        # sends a test push to the configured topic
```

## Known limits

- Only towns that post on cttaxsales.com get full per-property research automatically. Town-page alerts
  for other towns include whatever the notice PDF yields; scanned PDFs need reading by hand.
- *The Day* legal notices aren't scraped (paywall/terms). Check them weekly for towns that don't post online.
- The value estimate uses the town-wide sales ratio. Assessor matches on condos can land on a neighboring
  unit (flagged). Treat numbers as a starting point.
- Not checked automatically: title search, bankruptcy (PACER), foreclosure cases (CT Judicial civil
  inquiry), probate, and the property's condition. Do these before bidding, and talk to a CT real estate attorney.
- If the state publishes a newer CAMA year, set `CT_CAMA_DATASET` or update `CAMA_ID` in `taxsales/enrich/ctdata.py`.
