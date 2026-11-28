"""Visual system for the dashboard: white, deep forest and black only."""
import html
import altair as alt
import pandas as pd
import streamlit as st

FOREST = "#0E3B2C"      # deep forest: primary
FOREST_700 = "#1B5640"
FOREST_500 = "#3E7A5E"
FOREST_300 = "#8FB8A2"
FOREST_100 = "#E4EEE8"
FOREST_50 = "#F3F7F4"
BLACK = "#0B0B0B"
INK_60 = "#555555"
WHITE = "#FFFFFF"

# Risk reads light-to-dark: calm forest tint for LOW, black for HIGH.
RISK_COLORS = {"LOW": FOREST_300, "MEDIUM": FOREST_500, "HIGH": BLACK}
RAISES, LOWERS = BLACK, FOREST_500

CSS = f"""
<style>
.block-container {{ padding-top: 2.2rem; max-width: 1280px; }}
h1, h2, h3 {{ letter-spacing: -0.01em; }}
[data-testid="stMetric"] {{ background: {WHITE}; }}
[data-testid="stMetricLabel"] p {{ color: {INK_60}; font-size: .82rem; text-transform: uppercase; letter-spacing: .04em; }}
/* Sidebar nav: hide the stock radio dot and style each row as a pill-style nav item. */
[data-testid="stSidebar"] [data-testid="stRadio"] [data-testid="stWidgetLabel"] {{ display: none; }}
[data-testid="stSidebar"] [data-testid="stRadioGroup"] {{ gap: 0; }}
[data-testid="stSidebar"] [data-testid="stRadioOption"] {{ display: block; width: 100%; padding: .5rem .7rem; margin-bottom: .1rem;
  border-radius: 9px; cursor: pointer; transition: background-color .12s ease; }}
[data-testid="stSidebar"] [data-testid="stRadioOption"]:hover {{ background: rgba(255,255,255,.07); }}
[data-testid="stSidebar"] [data-testid="stRadioOption"][data-selected="true"] {{ background: rgba(255,255,255,.16);
  box-shadow: inset 3px 0 0 {WHITE}; }}
[data-testid="stSidebar"] [data-testid="stRadioOption"] > div > div > div:first-child {{ display: none; }}
[data-testid="stSidebar"] [data-testid="stRadioOption"] [data-testid="stMarkdownContainer"] p {{ margin: 0; font-size: .92rem;
  font-weight: 500; color: #CFE3D7; }}
[data-testid="stSidebar"] [data-testid="stRadioOption"][data-selected="true"] [data-testid="stMarkdownContainer"] p {{
  color: {WHITE}; font-weight: 600; }}
.fa-eyebrow {{ color: {FOREST_500}; font: 600 .78rem/1 Inter, sans-serif; letter-spacing: .12em; text-transform: uppercase; margin-bottom: .45rem; }}
.fa-title {{ font: 700 2.1rem/1.15 "Space Grotesk", sans-serif; color: {BLACK}; margin: 0 0 .4rem; }}
.fa-lede {{ color: {INK_60}; font-size: 1.02rem; max-width: 760px; margin-bottom: .6rem; }}
.fa-hero {{ background: {FOREST}; color: {WHITE}; border-radius: 14px; padding: 2rem 2.2rem; margin: .4rem 0 1.2rem;
  background-image: radial-gradient(circle at 92% 10%, rgba(255,255,255,.10) 0, rgba(255,255,255,0) 42%); }}
.fa-hero h2 {{ color: {WHITE}; font: 700 2.15rem/1.12 "Space Grotesk", sans-serif; margin: 0 0 .6rem; max-width: 760px; }}
.fa-hero p {{ color: #D9E6DF; font-size: 1.02rem; max-width: 720px; margin: 0; }}
.fa-hero-stats {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 1.2rem 1.8rem; margin-top: 1.5rem; }}
.fa-hero-stats b {{ display: block; font: 700 2rem/1 "Space Grotesk", sans-serif; color: {WHITE}; }}
.fa-hero-stats span {{ color: #B9D0C3; font-size: .86rem; }}
.fa-badge {{ display: inline-block; padding: .18rem .7rem; border-radius: 999px; font: 600 .8rem/1.5 Inter, sans-serif; letter-spacing: .04em; }}
.fa-badge-LOW {{ background: {FOREST_100}; color: {FOREST}; border: 1px solid {FOREST_300}; }}
.fa-badge-MEDIUM {{ background: {FOREST_500}; color: {WHITE}; }}
.fa-badge-HIGH {{ background: {BLACK}; color: {WHITE}; }}
.fa-meter {{ margin: .4rem 0 1.4rem; }}
.fa-meter-track {{ position: relative; display: flex; height: 14px; border-radius: 999px; overflow: visible; }}
.fa-meter-track div.seg {{ flex: 1; }}
.fa-meter-track div.seg:first-child {{ border-radius: 999px 0 0 999px; }}
.fa-meter-track div.seg:last-child {{ border-radius: 0 999px 999px 0; }}
.fa-meter-pin {{ position: absolute; top: -7px; width: 4px; height: 28px; background: {BLACK}; border: 2px solid {WHITE};
  border-radius: 3px; box-shadow: 0 0 0 1px {BLACK}; transform: translateX(-50%); }}
.fa-meter-labels {{ display: flex; justify-content: space-between; color: {INK_60}; font-size: .78rem; margin-top: .45rem; }}
.fa-step {{ border: 1px solid #D3DED7; border-radius: 12px; padding: 1rem 1.1rem; height: 100%; background: {WHITE}; }}
.fa-step b {{ display: inline-flex; align-items: center; justify-content: center; width: 1.7rem; height: 1.7rem; border-radius: 50%;
  background: {FOREST}; color: {WHITE}; font: 700 .85rem/1 "Space Grotesk", sans-serif; margin-bottom: .6rem; }}
.fa-step h4 {{ font: 600 1rem/1.25 "Space Grotesk", sans-serif; margin: 0 0 .3rem; color: {BLACK}; }}
.fa-step p {{ font-size: .86rem; color: {INK_60}; margin: 0; }}
.fa-callout {{ border-left: 4px solid {FOREST}; background: {FOREST_50}; padding: .9rem 1.1rem; border-radius: 0 10px 10px 0; margin: .4rem 0 1rem; }}
.fa-callout b {{ color: {FOREST}; }}
.fa-brand {{ font: 700 1.3rem/1.1 "Space Grotesk", sans-serif; color: {WHITE}; margin: .2rem 0 .1rem; }}
.fa-brand-sub {{ color: #B9D0C3; font-size: .8rem; margin-bottom: 1rem; }}
.fa-side-note {{ color: #B9D0C3; font-size: .78rem; line-height: 1.45; border-top: 1px solid #2A5C48; padding-top: .8rem; margin-top: .8rem; }}
</style>
"""

def apply():
    st.html(CSS)
    alt.theme.register("forest", enable=True)(_altair_theme)

def chart(c):
    """Render with our palette rather than Streamlit's default chart theme."""
    st.altair_chart(c, theme=None, width="stretch")

def _altair_theme():
    return alt.theme.ThemeConfig({"config": {
        "font": "Inter, sans-serif", "background": WHITE,
        "view": {"stroke": None},
        "axis": {"labelColor": INK_60, "titleColor": BLACK, "gridColor": "#E7EDE9", "domainColor": "#C9D6CE",
                 "tickColor": "#C9D6CE", "labelFontSize": 12, "titleFontSize": 12, "titleFontWeight": 600},
        "legend": {"labelColor": BLACK, "titleColor": BLACK, "labelFontSize": 12, "titleFontSize": 12},
        "title": {"font": "Space Grotesk, sans-serif", "fontSize": 15, "color": BLACK, "anchor": "start"},
        "range": {"category": [FOREST, BLACK, FOREST_500, FOREST_300, INK_60]},
        "bar": {"color": FOREST}, "line": {"color": FOREST}, "point": {"color": FOREST}}})

def header(eyebrow, title, lede=None):
    parts = [f'<div class="fa-eyebrow">{html.escape(eyebrow)}</div>', f'<div class="fa-title">{html.escape(title)}</div>']
    if lede:
        parts.append(f'<div class="fa-lede">{html.escape(lede)}</div>')
    st.html("".join(parts))

def badge(risk):
    risk = str(risk)
    return f'<span class="fa-badge fa-badge-{html.escape(risk)}">{html.escape(risk)}</span>'

def callout(text_html):
    st.html(f'<div class="fa-callout">{text_html}</div>')

def meter_position(p, thresholds):
    """Piecewise position (0-100) so each band gets one third of the track."""
    low, mid = thresholds["low_upper"], thresholds["medium_upper"]
    p = min(max(float(p), 0.0), 1.0)
    if p < low:
        return 100 / 3 * (p / low if low else 0)
    if p < mid:
        return 100 / 3 * (1 + (p - low) / (mid - low))
    return 100 / 3 * (2 + (p - mid) / (1 - mid if mid < 1 else 1))

def risk_meter(p, thresholds):
    pos = meter_position(p, thresholds)
    segs = "".join(f'<div class="seg" style="background:{RISK_COLORS[r]}"></div>' for r in ("LOW", "MEDIUM", "HIGH"))
    st.html(f'''<div class="fa-meter"><div class="fa-meter-track">{segs}<div class="fa-meter-pin" style="left:{pos:.2f}%"></div></div>
<div class="fa-meter-labels"><span>LOW &lt; {thresholds["low_upper"]:.1%}</span><span>MEDIUM &lt; {thresholds["medium_upper"]:.1%}</span><span>HIGH ≥ {thresholds["medium_upper"]:.1%}</span></div></div>''')

def steps(items):
    cols = st.columns(len(items))
    for i, (col, (title, text)) in enumerate(zip(cols, items), start=1):
        col.html(f'<div class="fa-step"><b>{i}</b><h4>{html.escape(title)}</h4><p>{html.escape(text)}</p></div>')

def signal_chart(factors, labeler):
    if not factors:
        return None
    d = pd.DataFrame([{"Signal": labeler(f["feature"]), "Effect": f["contribution_percentage_points"],
        "Direction": "Raises risk" if f["contribution"] > 0 else "Lowers risk"} for f in factors])
    return alt.Chart(d).mark_bar(cornerRadiusEnd=4, height=20).encode(
        x=alt.X("Effect:Q", title="Effect on score (percentage points)"),
        y=alt.Y("Signal:N", sort="-x", title=None, axis=alt.Axis(labelLimit=260)),
        color=alt.Color("Direction:N", scale=alt.Scale(domain=["Raises risk", "Lowers risk"], range=[RAISES, LOWERS]),
                        legend=alt.Legend(orient="bottom", title=None)),
        tooltip=["Signal", alt.Tooltip("Effect:Q", format="+.2f")]).properties(height=max(160, 42 * len(d)))
