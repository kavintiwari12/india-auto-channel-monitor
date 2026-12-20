# Assumptions log

Every judgment call, dated. When you change a number in `settings.toml` or a row in `maker_map.csv`, add a line here. Interviewers will ask about these.

| Date | Area | Assumption | Why | Effect if wrong |
|---|---|---|---|---|
| YYYY-MM-DD | Scope | OEMs tracked: ... | Listed, report monthly domestic dispatches separately | — |
| YYYY-MM-DD | Base month | 2025-01 | 24 months of history, which covers the Sept 2025 GST rate cut and the festive inventory cycle | Build (days) is relative to this month |
| YYYY-MM-DD | VAHAN filters | PV = `<categories/classes you ticked>`; 2W = `<...>` | Match the OEMs' own segment definitions | Wrong filters leak tractors/LCVs into PV |
| YYYY-MM-DD | Coverage factor | PV = x.xxx, 2W = x.xxx | Calibrated with `--calibrate` over `<window>` against FADA inventory days | Shifts the level of retail, so the build accumulates faster or slower |
| YYYY-MM-DD | Wholesale | Domestic only. Excludes exports and supplies to other OEMs | VAHAN only sees domestic registrations | Overstates build |
| YYYY-MM-DD | Registration lag | Ignored; 3-month rolling averages smooth month-end timing | A sale and its registration can fall in different months | Single-month noise |
| YYYY-MM-DD | Maker mapping | Verified each pattern against `unmapped_makers.csv` | VAHAN maker names differ from brand names | Missing EV subsidiaries understates retail |

## Known limitations
- Measures the change in dealer stock since the base month, not the absolute level.
- Shares are among tracked OEMs only, not the whole industry.
- VAHAN numbers for recent months get revised as late registrations come in. Re-download the current year each month.
