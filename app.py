"""
Auto Channel-Inventory Monitor: Streamlit dashboard.
Run locally:  streamlit run app.py
Reads data/processed/monitor.csv, which src/build.py creates.
"""

from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data" / "processed" / "monitor.csv"
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]

st.set_page_config(page_title="India Auto Channel-Inventory Monitor", layout="wide")


@st.cache_data
def load() -> pd.DataFrame:
    df = pd.read_csv(DATA)
    df["month"] = pd.to_datetime(df["month"])
    return df


if not DATA.exists():
    st.error("No data yet. Run `python src/build.py` first, then commit data/processed/monitor.csv.")
    st.stop()

df = load()

st.title("India Auto Channel-Inventory Monitor")
st.caption("Factory dispatches (wholesale) vs VAHAN registrations (retail). "
           "Updated monthly. Independent analysis of public data. Not investment advice.")

# ---- filters: one row above the charts
c1, c2 = st.columns([1, 3])
segment = c1.selectbox("Segment", sorted(df["segment"].unique()))
seg_oems = sorted(df.loc[df["segment"] == segment, "oem"].unique())
# colour follows the OEM (fixed slot per OEM within a segment), so filtering never repaints survivors
color_scale = alt.Scale(domain=seg_oems, range=[SERIES[i % len(SERIES)] for i in range(len(seg_oems))])
picked = c2.multiselect("OEMs", seg_oems, default=seg_oems)
d = df[(df["segment"] == segment) & (df["oem"].isin(picked))]
if d.empty:
    st.info("Pick at least one OEM.")
    st.stop()

latest = d["month"].max()
st.subheader(f"Latest month: {latest:%b %Y}")
snap = (d[d["month"] == latest]
        .assign(**{"Wholesale/retail (3m)": lambda x: x["ratio_r"].round(2),
                   "Build since base (days)": lambda x: x["build_days"].round(0),
                   "Share gap (pp)": lambda x: x["share_gap_pp"].round(1),
                   "Flag": lambda x: x["flag"].map({True: "⚠ Channel build", False: "—"})})
        [["oem", "domestic_wholesale", "retail_adj", "Wholesale/retail (3m)",
          "Build since base (days)", "Share gap (pp)", "Flag"]]
        .rename(columns={"oem": "OEM", "domestic_wholesale": "Wholesale", "retail_adj": "Retail (adj.)"}))
st.dataframe(snap, hide_index=True, width="stretch")

tab1, tab2, tab3, tab4 = st.tabs(["Inventory build", "Wholesale vs retail", "Share gap", "Data & method"])

hover = alt.selection_point(fields=["month"], nearest=True, on="pointerover", empty=False)

with tab1:
    st.markdown("**Stock pushed into dealers since the base month, in days of retail sales.** "
                "Above zero = OEM shipped more than customers registered.")
    base = alt.Chart(d).encode(x=alt.X("month:T", title=None))
    lines = base.mark_line(strokeWidth=2).encode(
        y=alt.Y("build_days:Q", title="Days of retail"),
        color=alt.Color("oem:N", scale=color_scale, legend=alt.Legend(title=None, orient="top")))
    rule = base.mark_rule(color="#999").encode(
        opacity=alt.condition(hover, alt.value(0.6), alt.value(0)),
        tooltip=[alt.Tooltip("month:T", format="%b %Y")] +
                [alt.Tooltip("build_days:Q", format=".0f", title="Build (days)")]).add_params(hover)
    pts = lines.mark_point(size=60, filled=True).encode(
        opacity=alt.condition(hover, alt.value(1), alt.value(0)),
        tooltip=["oem:N", alt.Tooltip("month:T", format="%b %Y"),
                 alt.Tooltip("build_days:Q", format=".0f", title="Build (days)"),
                 alt.Tooltip("ratio_r:Q", format=".2f", title="W/R ratio (3m)")])
    zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color="#666").encode(y="y:Q")
    st.altair_chart((zero + lines + rule + pts).properties(height=420), width="stretch")

with tab2:
    oem = st.selectbox("OEM", picked, key="oem_wr")
    s = d[d["oem"] == oem].melt(id_vars="month", value_vars=["domestic_wholesale", "retail_adj"],
                                var_name="series", value_name="units")
    s["series"] = s["series"].map({"domestic_wholesale": "Wholesale (dispatch)",
                                   "retail_adj": "Retail (VAHAN, adj.)"})
    ch = alt.Chart(s).mark_line(strokeWidth=2, point=alt.OverlayMarkDef(size=40)).encode(
        x=alt.X("month:T", title=None),
        y=alt.Y("units:Q", title="Units", scale=alt.Scale(zero=True)),
        color=alt.Color("series:N", scale=alt.Scale(range=[SERIES[1], SERIES[0]]),
                        legend=alt.Legend(title=None, orient="top")),
        tooltip=["series:N", alt.Tooltip("month:T", format="%b %Y"), alt.Tooltip("units:Q", format=",.0f")])
    st.altair_chart(ch.properties(height=420), width="stretch")

with tab3:
    st.markdown("**Wholesale share minus retail share among tracked OEMs, latest month (percentage points).** "
                "Positive = the OEM's dispatch share runs ahead of what customers are buying.")
    lm = d[d["month"] == latest]
    bars = alt.Chart(lm).mark_bar(cornerRadiusEnd=4).encode(
        x=alt.X("share_gap_pp:Q", title="Percentage points"),
        y=alt.Y("oem:N", sort="-x", title=None),
        color=alt.Color("oem:N", scale=color_scale, legend=None),
        tooltip=["oem:N", alt.Tooltip("share_gap_pp:Q", format="+.1f", title="Share gap (pp)"),
                 alt.Tooltip("wholesale_share:Q", format=".1%"), alt.Tooltip("retail_share:Q", format=".1%")])
    st.altair_chart(bars.properties(height=60 + 40 * len(lm)), width="stretch")

with tab4:
    st.markdown("""
**Method.** Retail = VAHAN registrations for the OEM's maker names × a coverage factor for states VAHAN
doesn't capture. Wholesale = domestic dispatches from the OEM's monthly exchange filing (exports excluded).
Build (days) = cumulative (wholesale − retail) since the base month ÷ 3-month average daily retail.
It measures *change* in dealer stock, not the absolute level. Full assumptions: `ASSUMPTIONS.md` in the repo.
""")
    st.dataframe(d.assign(month=d["month"].dt.strftime("%Y-%m")), hide_index=True, width="stretch")
    st.download_button("Download CSV", d.to_csv(index=False), file_name=f"monitor_{segment}.csv")
