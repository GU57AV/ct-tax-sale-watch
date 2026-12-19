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

## Bidding: registration and requirements

> Not legal advice. Rules are set **per sale**: the "AUCTION NOTICES" section of each property's notice
> (linked in every alert) is what governs. Confirm with the tax collector or auction attorney before you go.

### What state law sets (CGS § 12-157), same in every town

- **The tax collector sets the auction rules.** The statute lets the collector publish or announce rules for
  conducting the auction and for how winners pay. That's why deposits and deadlines can vary by town.
- **Six-month redemption.** The collector signs the deed but holds it unrecorded for six months. The owner or
  any recorded lienholder can redeem during that time. You can't enter, alter or resell the property meanwhile
  (you may insure it). If nobody redeems, the deed is recorded and title passes to you.
- **If it's redeemed,** you get back your full bid plus interest at 1.5% per month (18% a year) from the sale
  date, prorated, so at most about 9% if they redeem on the last day. If the IRS holds a lien it gets 120
  extra days to redeem, and that portion earns 0.5% per month.
- **Excess proceeds** (bid minus what was owed) go to the Superior Court for the former owner and lienholders.
  The buyer can't claim them.
- **What survives the sale:** easements, some later municipal taxes and water/sewer charges, and any liens the
  notice lists under "SURVIVING ENCUMBRANCES" (the tracker flags these). Most mortgages, judgment liens and
  state and federal liens are wiped out. Removing occupants after title passes is the buyer's job, through
  legal eviction only.

### Standard terms at Pullman & Comley auctions (cttaxsales.com towns)

These are the terms in the current Clinton and East Hampton notices and in the firm's bidder agreement:

| Item | Requirement |
|---|---|
| Registration | **At the auction only**, in person or by an authorized representative. Don't ask for forms ahead of time. |
| Bring | Government-issued photo ID; Social Security number (individual) or federal EIN (entity); a pen; a signed power of attorney or other written authorization if bidding for someone else |
| Deposit | **$5,000 per property** (unless the notice says otherwise), certified funds, payable to **"Pullman & Comley, Trustee"**, or payable to yourself and endorsed at the auction. Losing bidders get it back on the spot. |
| Not accepted | Cash, personal checks, home equity line checks, post-dated checks, checks more than 6 months old |
| Balance | Within **5 calendar days**: by wire or overnighted certified check by **4:00 p.m.** (next business day if it falls on a weekend or holiday). No drop-offs. Miss it and you **forfeit the whole deposit**; the next-highest bidder may be offered the property. |
| Who can't bid | The owner, lienholders and encumbrancers of that property. Some towns also bar anyone who owes that town delinquent taxes. |
| Agreement | You sign a bidder agreement: you did your own research, the sale is "as is" with no guarantees, the auction attorney represents only the town, and you won't trespass or contact occupants. |
| Minimum bid | Usually the total delinquency plus auction costs. You pay **your bid**, not the taxes on top of it. Don't request a "payoff": those are for owners stopping the sale. |
| Questions | Atty. Adam J. Cohen, Pullman & Comley: 203-330-2230, ajcohen@pullcom.com (after reading cttaxsales.com) |

### Town by town (as of December 2026)

Each collector picks the terms and often the attorney for each sale, so a past format isn't guaranteed next
time. Phone numbers marked * come from a third-party directory; confirm them on the town's website.

| Town | Tax collector | How sales have run / what's known |
|---|---|---|
| **Clinton** | Town Hall, 54 East Main St | **Sale scheduled Feb 23, 2027, 10:00 a.m., Clinton Town Hall.** Pullman & Comley terms above. 13 properties on cttaxsales.com. |
| **East Hampton** | Kristy Merrifield, (860) 267-2300 | **Sale scheduled Feb 23, 2027, 1:00 p.m., East Hampton Town Hall, 1 Community Dr.** Pullman & Comley terms above. 26 properties. |
| **North Stonington** | Zayne Ring, (860) 535-2877 x120 | Last sale Jan 6, 2026 at the North Stonington Education Center, handled through Atty. Adam Cohen (Pullman & Comley), so expect the standard terms. |
| **Colchester** | Michele Wyatt, (860) 537-7210 | Sales held at Town Hall, 127 Norwich Ave. The tax office has sold a **$20 bidder information packet** (process, bidding rules, property list, statutes) before each sale. |
| **Norwich** | (860) 823-3760* | Has used **court tax foreclosure auctions**, not § 12-157 sales: a court-appointed attorney runs them, sales need court approval, the deposit is set per property (one was $31,000), and the balance is due 30 days after approval. Different rules: read the court's notice. |
| **New London** | (860) 447-5208, 15 Masonic St | Has held tax auctions (e.g. 2019, with a delinquent list posted at City Hall). No current terms online. |
| **Groton** | Melissa McGuire, 860-441-6670 option 4 | Collects for the town, nine taxing districts and the sewer district, so a sale could be for district or sewer charges. No recent sale terms online. |
| **East Lyme** | Christine Dixon, (860) 691-4109 | No recent tax sale found online. |
| **Old Lyme** | Suzanne Thompson, 860-434-1605 x216/217 | No recent tax sale found online. |
| **Lyme** | Cynthia Beers, 860-434-8092* | No recent tax sale found online. Its website blocks automated checks, so look at it by hand. |
| **Waterford** | 860-444-5815* | No recent tax sale found online. |
| **Montville** | David Greaves, 860-848-6775 | No recent tax sale found online. |
| **Stonington** | (860) 535-5080, 152 Elm St | No recent tax sale found online. New website: stonington-ct.gov/1414/Tax-Collector |
| **Salem** | 860-859-3873 (Town Hall) | No recent tax sale found online. |
| **Ledyard** | 860-464-3233* | No recent tax sale found online. |
| **Preston** | 860-887-5581* | No recent tax sale found online. |
| **East Haddam** | Denise Dill, (860) 873-5033 | No recent tax sale found online. |

"No recent tax sale found online" means nothing turned up in a web search in December 2026. The tracker
watches these towns and will alert you when a notice appears; then call the collector for that sale's terms.

### Before auction day

1. Read the property's notice in full, especially SURVIVING ENCUMBRANCES, PERSONS NOTIFIED and AUCTION NOTICES.
2. Look from the street only (no trespassing), and check the assessor card, land records and flood zone.
3. Run a title search, and check bankruptcy (PACER) and court cases (CT Judicial civil party search).
4. Get one certified/bank check **per property** you might win, for the deposit amount in the notice.
5. Have the full balance ready to wire within 5 days. Budget for surviving liens, insurance, and the
   possibility that you only earn interest because the owner redeems.
6. Talk to a Connecticut real estate attorney before bidding.

Sources: CGS § 12-157 (cga.ct.gov), Pullman & Comley's "General Information About Tax Sales" and bidder
agreement (cttaxsales.com), current Clinton and East Hampton notices, North Stonington tax sale notice,
Colchester tax sale page, The Day reporting on Norwich and New London auctions, CT OPM tax collector list.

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
- Lyme's website blocks automated requests, so only its cttaxsales.com listings are tracked automatically.
- The value estimate uses the town-wide sales ratio. Assessor matches on condos can land on a neighboring
  unit (flagged). Treat numbers as a starting point.
- Not checked automatically: title search, bankruptcy (PACER), foreclosure cases (CT Judicial civil
  inquiry), probate, and the property's condition. Do these before bidding, and talk to a CT real estate attorney.
- If the state publishes a newer CAMA year, set `CT_CAMA_DATASET` or update `CAMA_ID` in `taxsales/enrich/ctdata.py`.
