# India Auto Channel-Inventory Monitor

**Question:** Are Indian automakers shipping more vehicles to dealers than customers are actually buying?

OEMs report factory dispatches (wholesale) on the 1st of every month, and the market reacts to those numbers. Dispatches aren't demand, though. This project compares them with VAHAN vehicle registrations, which are a close proxy for retail sales. It tracks how much stock each OEM has pushed into its dealer network, measured in days of retail sales.

**Live dashboard:** `<paste your Streamlit URL here>`
**Monthly notes:** `<paste your Substack URL here>`

![Inventory build, PV](charts/build_days_PV.png)

## Latest read (`<Month YYYY>`)
- `<One-line takeaway 1>`
- `<One-line takeaway 2>`
- `<What I expect next quarter and what would prove me wrong>`

## Method
| Metric | Definition |
|---|---|
| Retail (adj.) | VAHAN registrations for the OEM's maker names × coverage factor (VAHAN excludes some states) |
| Wholesale | Domestic dispatches from the OEM's monthly exchange filing (exports and supplies to other OEMs excluded) |
| Gap | Wholesale − Retail (adj.). Positive = stock pushed into the channel |
| Build (days) | Cumulative gap since the base month ÷ 3-month average daily retail |
| W/R ratio (3m) | 3-month average wholesale ÷ 3-month average retail |
| Share gap (pp) | Wholesale share − retail share among the tracked OEMs |
| Flag | W/R ratio > 1.10 **and** build > 10 days (thresholds in `settings.toml`) |

**What this does not measure:** the absolute level of dealer stock. It measures the *change* since the base month. FADA's published inventory days are used as an industry cross-check. All judgment calls are logged in [ASSUMPTIONS.md](ASSUMPTIONS.md).

## Data sources (all free and public)
- **Registrations:** VAHAN dashboard, Ministry of Road Transport & Highways (vahan.parivahan.gov.in/vahan4dashboard)
- **Dispatches:** each OEM's monthly sales filing on BSE/NSE
- **Industry cross-check:** FADA monthly retail press releases (fada.in)

## Repo layout
```
data/raw/vahan/          VAHAN exports: vahan_<SEGMENT>_<YEAR>.xlsx
data/inputs/             wholesale.csv, maker_map.csv, fada_anchors.csv (hand-collected, each row sourced)
data/processed/          monitor.csv (built), plus data-quality files
src/build.py             parsing, mapping, metrics, charts
app.py                   Streamlit dashboard
settings.toml            every tunable assumption
ASSUMPTIONS.md           dated log of every judgment call
```

## Reproduce it
```bash
pip install -r requirements.txt
python src/build.py
streamlit run app.py
```

## Monthly update (about 2 hours)
1. On the 1st–2nd, add the OEMs' dispatch numbers to `data/inputs/wholesale.csv`.
2. On the 2nd–3rd, re-download the current-year VAHAN files (overwrite them).
3. In the first week, add FADA's numbers to `data/inputs/fada_anchors.csv` once they're published.
4. Run `python src/build.py`, then review `unmapped_makers.csv` and `coverage_check.csv`.
5. Commit and push. The dashboard redeploys automatically.

---
*Independent analysis of public data for educational purposes. Not investment advice or a recommendation to buy or sell any security.*
