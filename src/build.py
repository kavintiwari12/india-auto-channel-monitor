"""
Auto Channel-Inventory Monitor: build step.

Turns VAHAN registration exports + OEM wholesale filings into one tidy table
(data/processed/monitor.csv) and static charts (charts/*.png).

Usage (run from the repo root):
    python src/build.py                                # normal monthly build
    python src/build.py --calibrate PV 2025-04 2026-03 # estimate the VAHAN coverage factor

Inputs (see README.md for how to collect each one):
    data/raw/vahan/vahan_<SEGMENT>_<YEAR>.xlsx   VAHAN report, Y-axis = Maker, X-axis = Month Wise
    data/inputs/vahan_long.csv  (optional)       month,segment,vahan_maker,registrations
    data/inputs/wholesale.csv                    month,oem,segment,domestic_wholesale,source_url,notes
    data/inputs/maker_map.csv                    pattern,oem,segment,verified,notes
    data/inputs/fada_anchors.csv                 month,segment,fada_retail,inventory_days_low,inventory_days_high,source_url
"""

from __future__ import annotations

import argparse
import re
import sys
import tomllib
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW_VAHAN = ROOT / "data" / "raw" / "vahan"
INPUTS = ROOT / "data" / "inputs"
PROCESSED = ROOT / "data" / "processed"
CHARTS = ROOT / "charts"

MONTHS = {m: i for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], start=1)}
FILE_RE = re.compile(r"vahan_([A-Za-z0-9]+)_(\d{4})", re.IGNORECASE)


# --------------------------------------------------------------------------- settings
def load_settings() -> dict:
    with open(ROOT / "settings.toml", "rb") as f:
        return tomllib.load(f)


# --------------------------------------------------------------------------- VAHAN
def _month_from_header(cell) -> int | None:
    if cell is None or (isinstance(cell, float) and pd.isna(cell)):
        return None
    text = str(cell).strip().upper()[:3]
    return MONTHS.get(text)


def parse_vahan_file(path: Path) -> pd.DataFrame:
    """Parse one VAHAN export (rows = makers, columns = months) into long format."""
    m = FILE_RE.search(path.stem)
    if not m:
        raise ValueError(f"{path.name}: name it vahan_<SEGMENT>_<YEAR>.xlsx, e.g. vahan_PV_2026.xlsx")
    segment, year = m.group(1).upper(), int(m.group(2))

    raw = pd.read_excel(path, header=None, dtype=object)

    # 1. find the header row that contains the word "Maker"
    maker_row, maker_col = None, None
    for r in range(min(len(raw), 30)):
        for c in range(raw.shape[1]):
            if str(raw.iat[r, c]).strip().upper() == "MAKER":
                maker_row, maker_col = r, c
                break
        if maker_row is not None:
            break
    if maker_row is None:
        raise ValueError(f"{path.name}: could not find a 'Maker' header. Was the Y-axis set to Maker?")

    # 2. month labels sit on the Maker row or up to two rows below it
    month_cols, header_end = {}, maker_row
    for r in range(maker_row, min(maker_row + 3, len(raw))):
        found = {c: _month_from_header(raw.iat[r, c]) for c in range(raw.shape[1])}
        found = {c: mo for c, mo in found.items() if mo is not None}
        if len(found) > len(month_cols):
            month_cols, header_end = found, r
    if not month_cols:
        raise ValueError(f"{path.name}: no month columns found. Was the X-axis set to Month Wise?")

    # 3. read maker rows below the header
    records = []
    for r in range(header_end + 1, len(raw)):
        maker = raw.iat[r, maker_col]
        if maker is None or (isinstance(maker, float) and pd.isna(maker)):
            continue
        maker = str(maker).strip()
        if not maker or maker.upper().startswith("TOTAL"):
            continue
        for c, mo in month_cols.items():
            val = pd.to_numeric(str(raw.iat[r, c]).replace(",", ""), errors="coerce")
            if pd.notna(val):
                records.append({"month": pd.Period(year=year, month=mo, freq="M"),
                                "segment": segment, "vahan_maker": maker,
                                "registrations": float(val)})
    out = pd.DataFrame(records)
    if out.empty:
        raise ValueError(f"{path.name}: parsed zero rows; open the file and check its layout")
    return out


def load_vahan() -> pd.DataFrame:
    frames = []
    for path in sorted(RAW_VAHAN.glob("vahan_*.xls*")):
        frames.append(parse_vahan_file(path))
        print(f"  parsed {path.name}: {len(frames[-1]):,} maker-month rows")
    long_csv = INPUTS / "vahan_long.csv"
    if long_csv.exists():
        df = pd.read_csv(long_csv)
        if not df.empty:
            df["month"] = pd.PeriodIndex(df["month"], freq="M")
            df["segment"] = df["segment"].str.upper()
            frames.append(df[["month", "segment", "vahan_maker", "registrations"]])
            print(f"  loaded vahan_long.csv: {len(df):,} rows")
    if not frames:
        sys.exit("No VAHAN data found. Put exports in data/raw/vahan/ (see README step 3).")
    vahan = pd.concat(frames, ignore_index=True)
    # A month that appears in two files is double counting: keep the last file read.
    return vahan.groupby(["month", "segment", "vahan_maker"], as_index=False)["registrations"].last()


def map_makers(vahan: pd.DataFrame, maker_map: pd.DataFrame) -> pd.DataFrame:
    maker_map = maker_map.copy()
    maker_map["segment"] = maker_map["segment"].str.upper()
    vahan = vahan.copy()
    vahan["oem"] = None
    for _, row in maker_map.iterrows():
        hit = (vahan["segment"] == row["segment"]) & vahan["oem"].isna() & \
              vahan["vahan_maker"].str.upper().str.contains(str(row["pattern"]).upper(), regex=False)
        vahan.loc[hit, "oem"] = row["oem"]

    # Write the biggest unmapped makers so you can check nothing important is missing.
    unmapped = (vahan[vahan["oem"].isna()]
                .groupby(["segment", "vahan_maker"], as_index=False)["registrations"].sum()
                .sort_values(["segment", "registrations"], ascending=[True, False])
                .groupby("segment").head(30))
    PROCESSED.mkdir(parents=True, exist_ok=True)
    unmapped.to_csv(PROCESSED / "unmapped_makers.csv", index=False)

    # Industry total per segment, used for the coverage check against FADA.
    industry = vahan.groupby(["month", "segment"], as_index=False)["registrations"].sum()
    industry = industry.rename(columns={"registrations": "vahan_industry"})

    mapped = (vahan.dropna(subset=["oem"])
              .groupby(["month", "segment", "oem"], as_index=False)["registrations"].sum()
              .rename(columns={"registrations": "retail_raw"}))
    return mapped, industry


# --------------------------------------------------------------------------- wholesale
def load_wholesale() -> pd.DataFrame:
    df = pd.read_csv(INPUTS / "wholesale.csv")
    if df.empty:
        sys.exit("wholesale.csv is empty. Fill it from the OEMs' monthly sales filings (README step 4).")
    df["month"] = pd.PeriodIndex(df["month"], freq="M")
    df["segment"] = df["segment"].str.upper()
    dupes = df.duplicated(["month", "oem", "segment"], keep=False)
    if dupes.any():
        print(df[dupes].to_string())
        sys.exit("wholesale.csv has duplicate month/oem/segment rows (shown above). Fix them first.")
    return df[["month", "oem", "segment", "domestic_wholesale"]]


# --------------------------------------------------------------------------- core metrics
def build_monitor(settings: dict) -> pd.DataFrame:
    print("Loading VAHAN ...")
    vahan = load_vahan()
    maker_map = pd.read_csv(INPUTS / "maker_map.csv")
    retail, industry = map_makers(vahan, maker_map)
    wholesale = load_wholesale()

    df = retail.merge(wholesale, on=["month", "segment", "oem"], how="outer", indicator=True)
    only_one = df[df["_merge"] != "both"]
    if not only_one.empty:
        print(f"  note: {len(only_one)} OEM-months have only retail or only wholesale; they are excluded.")
        only_one.drop(columns="_merge").to_csv(PROCESSED / "unmatched_rows.csv", index=False)
    df = df[df["_merge"] == "both"].drop(columns="_merge")

    base = pd.Period(settings["base_month"], freq="M")
    df = df[df["month"] >= base].sort_values(["segment", "oem", "month"]).reset_index(drop=True)
    n = int(settings["rolling_months"])
    factor = {k.upper(): float(v) for k, v in settings["coverage_factor"].items()}

    df["coverage_factor"] = df["segment"].map(factor).fillna(1.0)
    df["retail_adj"] = df["retail_raw"] * df["coverage_factor"]
    df["gap"] = df["domestic_wholesale"] - df["retail_adj"]          # + = stock pushed into channel

    g = df.groupby(["segment", "oem"], group_keys=False)
    df["wholesale_r"] = g["domestic_wholesale"].transform(lambda s: s.rolling(n, min_periods=n).mean())
    df["retail_r"] = g["retail_adj"].transform(lambda s: s.rolling(n, min_periods=n).mean())
    df["ratio_r"] = df["wholesale_r"] / df["retail_r"]
    df["cum_build_units"] = g["gap"].cumsum()
    df["daily_retail_r"] = df["retail_r"] / df["month"].dt.days_in_month
    df["build_days"] = df["cum_build_units"] / df["daily_retail_r"]

    # Shares among the OEMs you track (not the whole industry).
    seg_m = df.groupby(["segment", "month"])
    df["retail_share"] = df["retail_adj"] / seg_m["retail_adj"].transform("sum")
    df["wholesale_share"] = df["domestic_wholesale"] / seg_m["domestic_wholesale"].transform("sum")
    df["share_gap_pp"] = (df["wholesale_share"] - df["retail_share"]) * 100

    fl = settings["flags"]
    df["flag"] = (df["ratio_r"] > fl["ratio_threshold"]) & (df["build_days"] > fl["build_days_threshold"])

    df = df.merge(industry, on=["month", "segment"], how="left")
    return df


def coverage_check(df: pd.DataFrame) -> pd.DataFrame:
    """Compare VAHAN industry totals with FADA's published retail. Big gaps = wrong filters."""
    anchors = pd.read_csv(INPUTS / "fada_anchors.csv")
    if anchors.empty or anchors["fada_retail"].isna().all():
        print("  coverage check skipped: fada_anchors.csv has no fada_retail values yet.")
        return pd.DataFrame()
    anchors["month"] = pd.PeriodIndex(anchors["month"], freq="M")
    anchors["segment"] = anchors["segment"].str.upper()
    ind = df[["month", "segment", "vahan_industry"]].drop_duplicates()
    chk = anchors.merge(ind, on=["month", "segment"], how="inner")
    chk["vahan_vs_fada_pct"] = (chk["vahan_industry"] / chk["fada_retail"] - 1) * 100
    chk.to_csv(PROCESSED / "coverage_check.csv", index=False)
    print("  coverage check (VAHAN industry vs FADA retail, %):")
    shown = chk[["month", "segment", "vahan_vs_fada_pct"]].copy()
    shown["month"] = shown["month"].astype(str)
    print(shown.round(1).to_string(index=False))
    return chk


# --------------------------------------------------------------------------- calibration
def calibrate(segment: str, start: str, end: str) -> None:
    """
    Solve for the coverage factor k over a window:
        sum(wholesale) - change_in_channel_stock = k * sum(VAHAN retail)
    Channel-stock change comes from FADA's inventory days (midpoint) at the month before
    `start` and at `end`, applied to the tracked OEMs' average daily retail.
    """
    settings = load_settings()
    settings = {**settings, "coverage_factor": {segment: 1.0}}
    df = build_monitor(settings)
    seg = segment.upper()
    s, e = pd.Period(start, freq="M"), pd.Period(end, freq="M")
    w = df[(df["segment"] == seg) & (df["month"] >= s) & (df["month"] <= e)]
    if w.empty:
        sys.exit("No data in that window.")
    anchors = pd.read_csv(INPUTS / "fada_anchors.csv")
    anchors["month"] = pd.PeriodIndex(anchors["month"], freq="M")
    anchors["segment"] = anchors["segment"].str.upper()
    anchors["mid"] = anchors[["inventory_days_low", "inventory_days_high"]].mean(axis=1)
    a = anchors[anchors["segment"] == seg].set_index("month")["mid"]
    if (s - 1) not in a.index or e not in a.index:
        sys.exit(f"fada_anchors.csv needs inventory days for {seg} in {s - 1} and {e}.")
    sum_w = w["domestic_wholesale"].sum()
    sum_r = w["retail_raw"].sum()
    days_in_window = sum(p.days_in_month for p in pd.period_range(s, e, freq="M"))
    stock_change = (a[e] - a[s - 1]) * (sum_r / days_in_window)   # in raw-retail units (approx.)
    k = (sum_w - stock_change) / sum_r
    print(f"\n{seg} {s}..{e}: wholesale {sum_w:,.0f}, VAHAN retail {sum_r:,.0f}, "
          f"FADA stock change {a[s - 1]:.0f} -> {a[e]:.0f} days ({stock_change:,.0f} units)")
    print(f"Estimated coverage factor k = {k:.3f}")
    print(f'Paste into settings.toml under [coverage_factor]:  {seg} = {k:.3f}')
    print("Then log it in ASSUMPTIONS.md. A k far outside ~1.00-1.10 usually means a mapping or filter error.")


# --------------------------------------------------------------------------- charts
# Categorical slots from a validated palette, assigned in fixed order by OEM name
# so a given OEM keeps its colour across every chart.
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
TEXT, TEXT_2, GRID = "#191919", "#666666", "#e6e6e6"


def _style(ax):
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.tick_params(colors=TEXT_2, labelsize=9, length=0)
    ax.set_axisbelow(True)


def make_charts(df: pd.DataFrame) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    CHARTS.mkdir(exist_ok=True)
    plt.rcParams.update({"font.family": "DejaVu Sans", "text.color": TEXT})
    import matplotlib.dates as mdates
    import matplotlib.ticker as mticker
    # colour follows the OEM: fixed slot order within each segment
    color = {}
    for seg, d in df.groupby("segment"):
        for i, o in enumerate(sorted(d["oem"].unique())):
            color[o] = SERIES[i % len(SERIES)]
    latest = df["month"].max()
    fmt = mdates.DateFormatter("%b %y")

    # 1. Inventory build since base month, in days of retail, one line per OEM
    for seg, d in df.dropna(subset=["build_days"]).groupby("segment"):
        fig, ax = plt.subplots(figsize=(10, 5.6), dpi=200)
        _style(ax)
        ax.xaxis.set_major_formatter(fmt)
        ax.axhline(0, color=TEXT_2, linewidth=1)
        ends = []
        for oem, s in d.groupby("oem"):
            x = s["month"].dt.to_timestamp()
            ax.plot(x, s["build_days"], color=color[oem], linewidth=2)
            ends.append((s["build_days"].iloc[-1], oem, x.iloc[-1]))
        # direct labels at line ends, nudged apart so they don't collide
        ends.sort()
        min_gap = (d["build_days"].max() - d["build_days"].min()) * 0.06 or 1
        placed = []
        for yv, oem, xv in ends:
            y_lab = max(yv, placed[-1] + min_gap) if placed else yv
            placed.append(y_lab)
            ax.text(xv + pd.Timedelta(days=10), y_lab, f"{oem}  {yv:+.0f}d",
                    va="center", fontsize=9, color=TEXT, clip_on=False)
        ax.set_title(f"{seg}: stock pushed into dealers since {df['month'].min()}, in days of retail sales",
                     loc="left", fontsize=12, color=TEXT, pad=14)
        ax.set_ylabel("Days of retail (+ = build, − = drawdown)", color=TEXT_2, fontsize=9)
        fig.text(0.01, 0.01, "Source: VAHAN (MoRTH) registrations, OEM monthly sales filings. "
                 "Relative build vs base month, not absolute dealer stock. Not investment advice.",
                 fontsize=7.5, color=TEXT_2)
        fig.subplots_adjust(right=0.80, bottom=0.12)
        fig.savefig(CHARTS / f"build_days_{seg}.png")
        plt.close(fig)

    # 2. Wholesale vs retail for each OEM (the chart you post on LinkedIn)
    for (seg, oem), s in df.groupby(["segment", "oem"]):
        fig, ax = plt.subplots(figsize=(10, 5.6), dpi=200)
        _style(ax)
        x = s["month"].dt.to_timestamp()
        ax.plot(x, s["domestic_wholesale"] / 1000, color=SERIES[1], linewidth=2)
        ax.plot(x, s["retail_adj"] / 1000, color=SERIES[0], linewidth=2)
        ax.annotate("Wholesale (factory dispatch)", xy=(x.iloc[-1], s["domestic_wholesale"].iloc[-1] / 1000),
                    xytext=(8, 6), textcoords="offset points", fontsize=9, color=TEXT, annotation_clip=False)
        ax.annotate("Retail (VAHAN, adjusted)", xy=(x.iloc[-1], s["retail_adj"].iloc[-1] / 1000),
                    xytext=(8, -10), textcoords="offset points", fontsize=9, color=TEXT, annotation_clip=False)
        ax.xaxis.set_major_formatter(fmt)
        ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
        ax.set_title(f"{oem} ({seg}): factory dispatches vs registrations, '000 units",
                     loc="left", fontsize=12, color=TEXT, pad=14)
        fig.text(0.01, 0.01, "Source: VAHAN (MoRTH), company filings. Not investment advice.",
                 fontsize=7.5, color=TEXT_2)
        fig.subplots_adjust(right=0.78, bottom=0.12)
        safe = re.sub(r"[^A-Za-z0-9]+", "_", oem).strip("_")
        fig.savefig(CHARTS / f"wholesale_vs_retail_{seg}_{safe}.png")
        plt.close(fig)
    print(f"  charts written to {CHARTS.relative_to(ROOT)}/ (latest month {latest})")


# --------------------------------------------------------------------------- main
def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--calibrate", nargs=3, metavar=("SEGMENT", "START", "END"))
    p.add_argument("--no-charts", action="store_true")
    args = p.parse_args()

    if args.calibrate:
        calibrate(*args.calibrate)
        return

    settings = load_settings()
    df = build_monitor(settings)
    coverage_check(df)
    out = df.copy()
    out["month"] = out["month"].astype(str)
    out.round(4).to_csv(PROCESSED / "monitor.csv", index=False)
    print(f"  wrote data/processed/monitor.csv ({len(out):,} rows)")

    latest = df["month"].max()
    snap = df[df["month"] == latest][["segment", "oem", "domestic_wholesale", "retail_adj",
                                      "ratio_r", "build_days", "share_gap_pp", "flag"]]
    print(f"\nLatest month {latest}:")
    print(snap.round(2).to_string(index=False))
    if not args.no_charts:
        make_charts(df)


if __name__ == "__main__":
    main()
