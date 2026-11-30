# reactive_pricing_engine/app.py

import math
import random
import time
from datetime import datetime, timezone

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf

import pricing_engine
from constants import PORTFOLIO_CONFIG, RISK_FREE_RATE, DEFAULT_TICK_INTERVAL
from dag_engine.node import MarketDataNode
from dag_engine.instruments import EuropeanOption
from dag_engine.portfolio import PortfolioBook

st.set_page_config(
    page_title="Athena Reactive Pricing Engine",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded",
)

# --- Custom Institutional Terminal CSS ---
st.markdown("""
<style>
    .block-container { padding-top: 1.5rem; padding-bottom: 1rem; }
    div[data-testid="stMetric"] {
        background-color: #111827;
        border: 1px solid #1f2937;
        border-radius: 10px;
        padding: 14px 18px;
        box-shadow: 0 2px 6px rgba(0, 0, 0, 0.25);
    }
    div[data-testid="stMetricValue"] {
        font-family: 'JetBrains Mono', 'Fira Code', monospace;
        font-size: 1.55rem !important;
    }
    .telemetry-bar {
        background: linear-gradient(90deg, #0f172a 0%, #1e293b 100%);
        border-left: 4px solid #3b82f6;
        border-radius: 6px;
        padding: 10px 16px;
        font-family: monospace;
        font-size: 0.9rem;
        margin-bottom: 1rem;
    }
</style>
""", unsafe_allow_html=True)


@st.cache_data(ttl=300)
def fetch_ticker_market_data(ticker: str):
    tk = yf.Ticker(ticker)
    hist = tk.history(period="1d")
    if hist.empty:
        raise ValueError(f"No price data found for {ticker}")
    return float(hist["Close"].iloc[-1]), list(tk.options)


@st.cache_data(ttl=300)
def fetch_contract_params(ticker: str, expiration: str, opt_type: str, target_strike: float):
    tk = yf.Ticker(ticker)
    chain = tk.option_chain(expiration)
    df = chain.calls if opt_type == "Call" else chain.puts
    df = df[["strike", "impliedVolatility"]].dropna()
    idx = (df["strike"] - target_strike).abs().idxmin()
    row = df.loc[idx]
    iv = float(row["impliedVolatility"])
    return float(row["strike"]), (iv if iv > 0.01 else 0.25)


def load_book_from_constants():
    rate_node = MarketDataNode("RiskFreeRate", RISK_FREE_RATE)
    spot_nodes = {}
    book = PortfolioBook("Institutional_Options_Book")
    positions_meta = []
    now_dt = datetime.now(timezone.utc)

    for cfg in PORTFOLIO_CONFIG:
        ticker = cfg["ticker"].upper()
        opt_type = cfg["type"]
        qty = float(cfg["qty"])

        spot, expirations = fetch_ticker_market_data(ticker)
        if not expirations:
            continue

        if ticker not in spot_nodes:
            spot_nodes[ticker] = MarketDataNode(f"{ticker}_Spot", spot)

        exp_idx = min(cfg.get("expiry_index", 1), len(expirations) - 1)
        expiration = expirations[exp_idx]
        strike, sigma = fetch_contract_params(ticker, expiration, opt_type, spot * cfg.get("strike_pct", 1.0))

        exp_dt = datetime.strptime(expiration, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        T = max((exp_dt - now_dt).total_seconds() / 86400.0, 1.0) / 365.0

        cpp_type = pricing_engine.OptionType.Call if opt_type == "Call" else pricing_engine.OptionType.Put
        name = f"{ticker}_{expiration}_{strike:.1f}_{opt_type[0]}"

        option = EuropeanOption(
            name=name,
            spot_node=spot_nodes[ticker],
            strike_node=MarketDataNode(f"{name}_K", strike),
            time_node=MarketDataNode(f"{name}_T", T),
            rate_node=rate_node,
            vol_node=MarketDataNode(f"{name}_Vol", sigma),
            option_type=cpp_type,
            quantity=qty,
        )
        book.add_option(option)
        positions_meta.append({
            "Contract": name,
            "Ticker": ticker,
            "Type": opt_type,
            "Strike": strike,
            "Expiry": expiration,
            "IV": sigma * 100.0,
            "Qty": qty,
            "option_obj": option,
        })

    return rate_node, spot_nodes, book, positions_meta


def init_state():
    if "book" not in st.session_state:
        with st.spinner("Hydrating DAG from constants.py and live yfinance chains..."):
            rate_node, spot_nodes, book, positions_meta = load_book_from_constants()
        st.session_state.rate_node = rate_node
        st.session_state.spot_nodes = spot_nodes
        st.session_state.book = book
        st.session_state.positions_meta = positions_meta
        st.session_state.history = []
        st.session_state.prev_snap = book.get_snapshot()
        st.session_state.last_tick_info = None


def process_tick(ticker: str, new_spot: float):
    book: PortfolioBook = st.session_state.book
    st.session_state.prev_snap = book.get_snapshot()
    evals_before = sum(p.pricer_node.eval_count for p in book.positions)

    t0 = time.perf_counter_ns()
    st.session_state.spot_nodes[ticker].update_value(new_spot)
    snap = book.get_snapshot()
    latency_us = (time.perf_counter_ns() - t0) / 1_000.0

    recalc_count = sum(p.pricer_node.eval_count for p in book.positions) - evals_before

    st.session_state.last_tick_info = {
        "ticker": ticker,
        "spot": new_spot,
        "latency_us": latency_us,
        "recalc": recalc_count,
        "total_opts": len(book.positions),
    }
    st.session_state.history.append({
        "Time": datetime.now().strftime("%H:%M:%S"),
        "NPV": snap["NPV"],
        "Delta": snap["Delta"],
        "Latency": latency_us,
    })
    if len(st.session_state.history) > 100:
        st.session_state.history.pop(0)


def render_live_dag(positions_meta, last_tick_info):
    active_ticker = last_tick_info["ticker"] if last_tick_info else None
    did_recalc = bool(last_tick_info and last_tick_info["recalc"] > 0)

    lines = [
        'digraph DAG {',
        '  rankdir=LR;',
        '  bgcolor="transparent";',
        '  node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=10, fontcolor="white", margin="0.18,0.1"];',
        '  "Portfolio_NPV" [label="PortfolioBook\\n(Treetop NPV & Greeks)", fillcolor="#2563eb"];',
    ]

    seen_tickers = set()
    for meta in positions_meta:
        ticker = meta["Ticker"]
        contract = meta["Contract"]
        evals = meta["option_obj"].pricer_node.eval_count
        is_dirty = (ticker == active_ticker) and did_recalc

        node_color = "#dc2626" if is_dirty else "#15803d"
        edge_color = "#f97316" if is_dirty else "#475569"
        status = "RECALC" if is_dirty else "CACHED"

        if ticker not in seen_tickers:
            seen_tickers.add(ticker)
            spot = st.session_state.spot_nodes[ticker].get_value()
            lines.append(f'  "SPOT_{ticker}" [label="{ticker} Spot\\n${spot:,.2f}", fillcolor="{node_color}"];')

        lines.append(f'  "OPT_{contract}" [label="{contract}\\nC++ Evals: {evals} ({status})", fillcolor="{node_color}"];')
        lines.append(f'  "SPOT_{ticker}" -> "OPT_{contract}" [color="{edge_color}", penwidth={"2.5" if is_dirty else "1.0"}];')
        lines.append(f'  "OPT_{contract}" -> "Portfolio_NPV" [color="{edge_color}", penwidth={"2.5" if is_dirty else "1.0"}];')

    lines.append("}")
    st.graphviz_chart("\n".join(lines), use_container_width=True)


def plotly_dark_layout(fig, title, y_title):
    fig.update_layout(
        title=dict(text=title, font=dict(size=15, color="#e2e8f0")),
        yaxis_title=y_title,
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(17,24,39,0.6)",
        margin=dict(l=10, r=10, t=40, b=10),
        height=300,
        hovermode="x unified",
    )
    return fig


# --- App Execution ---
init_state()

with st.sidebar:
    st.header("⚡ Feed & Market Controls")
    run_feed = st.toggle("Stream Live Ticks", value=False)
    feed_mode = st.radio("Feed Mode", ["Simulated Live (GBM)", "Live yfinance Poll"])
    tick_interval = st.slider("Tick Interval (sec)", 0.2, 5.0, DEFAULT_TICK_INTERVAL, 0.2)

    st.divider()
    risk_free = st.slider("Risk-Free Rate (%)", 0.0, 10.0, RISK_FREE_RATE * 100.0, 0.25) / 100.0
    if risk_free != st.session_state.rate_node.get_value():
        st.session_state.rate_node.update_value(risk_free)

    if st.button("🔄 Reload Book from constants.py", use_container_width=True):
        st.session_state.clear()
        st.rerun()

# Header
st.markdown("### ⚡ Athena Reactive Options Pricing Engine")
st.caption("Python DAG Orchestration · C++17 Black-Scholes (Pybind11) · Live yfinance Book")

book: PortfolioBook = st.session_state.book

if run_feed and st.session_state.spot_nodes:
    chosen = random.choice(list(st.session_state.spot_nodes.keys()))
    if feed_mode == "Live yfinance Poll":
        try:
            process_tick(chosen, float(yf.Ticker(chosen).fast_info["last_price"]))
        except Exception as e:
            st.warning(f"Poll failed for {chosen}: {e}")
    else:
        curr = st.session_state.spot_nodes[chosen].get_value()
        dt = 1.0 / (252 * 6.5 * 3600)
        process_tick(chosen, curr * math.exp(0.25 * math.sqrt(dt) * random.gauss(0, 1) * 15.0))

snap = book.get_snapshot()
prev = st.session_state.prev_snap

# Top KPI Cards with Tick-over-Tick Deltas
c1, c2, c3, c4, c5, c6 = st.columns(6)
c1.metric("Portfolio NPV", f"${snap['NPV']:,.2f}", f"{snap['NPV'] - prev['NPV']:+.2f}")
c2.metric("Delta", f"{snap['Delta']:,.2f}", f"{snap['Delta'] - prev['Delta']:+.2f}")
c3.metric("Gamma", f"{snap['Gamma']:,.4f}", f"{snap['Gamma'] - prev['Gamma']:+.4f}")
c4.metric("Vega (1%)", f"${snap['Vega']:,.2f}", f"{snap['Vega'] - prev['Vega']:+.2f}")
c5.metric("Theta (1d)", f"${snap['Theta']:,.2f}", f"{snap['Theta'] - prev['Theta']:+.2f}")
c6.metric("Rho (1%)", f"${snap['Rho']:,.2f}", f"{snap['Rho'] - prev['Rho']:+.2f}")

# Telemetry Banner
if st.session_state.last_tick_info:
    info = st.session_state.last_tick_info
    skipped = info["total_opts"] - info["recalc"]
    st.markdown(
        f'<div class="telemetry-bar">'
        f'<b>LAST TICK:</b> {info["ticker"]} → ${info["spot"]:,.2f} &nbsp;|&nbsp; '
        f'<b>LATENCY:</b> {info["latency_us"]:.1f} µs &nbsp;|&nbsp; '
        f'<b>C++ RECALC:</b> {info["recalc"]}/{info["total_opts"]} ({skipped} cached)'
        f'</div>',
        unsafe_allow_html=True,
    )

# Build Positions DataFrame
rows = []
for meta in st.session_state.positions_meta:
    opt: EuropeanOption = meta["option_obj"]
    rows.append({
        "Contract": meta["Contract"],
        "Ticker": meta["Ticker"],
        "Type": meta["Type"],
        "Spot": st.session_state.spot_nodes[meta["Ticker"]].get_value(),
        "Strike": meta["Strike"],
        "IV (%)": meta["IV"],
        "Qty": meta["Qty"],
        "Position NPV": opt.price_node.get_value(),
        "Delta": opt.delta_node.get_value(),
        "Vega": opt.vega_node.get_value(),
        "C++ Evals": opt.pricer_node.eval_count,
    })
pos_df = pd.DataFrame(rows)

# Tabbed Workspace
tab_term, tab_dag, tab_risk = st.tabs(["📈 Live Terminal", "🕸️ Reactive DAG Topology", "📊 Risk Breakdown"])

with tab_term:
    if len(st.session_state.history) > 1:
        hist_df = pd.DataFrame(st.session_state.history)
        col_l, col_r = st.columns(2)
        with col_l:
            fig_npv = go.Figure(go.Scatter(
                x=hist_df["Time"], y=hist_df["NPV"],
                mode="lines", fill="tozeroy",
                line=dict(color="#3b82f6", width=2),
                fillcolor="rgba(59,130,246,0.15)",
            ))
            st.plotly_chart(plotly_dark_layout(fig_npv, "Live Portfolio NPV", "USD ($)"), use_container_width=True)
        with col_r:
            p95 = hist_df["Latency"].quantile(0.95)
            fig_lat = go.Figure(go.Scatter(
                x=hist_df["Time"], y=hist_df["Latency"],
                mode="lines", line=dict(color="#10b981", width=2),
            ))
            fig_lat.add_hline(y=p95, line_dash="dot", line_color="#f59e0b", annotation_text=f"P95: {p95:.1f} µs")
            st.plotly_chart(plotly_dark_layout(fig_lat, "DAG Tick Latency", "Microseconds (µs)"), use_container_width=True)
    else:
        st.info("Toggle **Stream Live Ticks** in the sidebar to start live NPV and latency telemetry.")

    max_evals = max(int(pos_df["C++ Evals"].max()), 10)
    st.dataframe(
        pos_df,
        use_container_width=True,
        hide_index=True,
        column_config={
            "Spot": st.column_config.NumberColumn(format="$%.2f"),
            "Strike": st.column_config.NumberColumn(format="$%.2f"),
            "IV (%)": st.column_config.NumberColumn(format="%.1f%%"),
            "Position NPV": st.column_config.NumberColumn(format="$%.2f"),
            "Delta": st.column_config.NumberColumn(format="%.2f"),
            "Vega": st.column_config.NumberColumn(format="$%.2f"),
            "C++ Evals": st.column_config.ProgressColumn(min_value=0, max_value=max_evals, format="%d"),
        },
    )

with tab_dag:
    st.caption("Red = Recalculated on last tick · Green = Cached (0 C++ math executed)")
    render_live_dag(st.session_state.positions_meta, st.session_state.last_tick_info)

with tab_risk:
    grouped = pos_df.groupby("Ticker", as_index=False)[["Position NPV", "Delta", "Vega"]].sum()
    c_a, c_b = st.columns(2)
    with c_a:
        fig_d = go.Figure(go.Bar(
            x=grouped["Ticker"], y=grouped["Delta"],
            marker_color=["#10b981" if v >= 0 else "#ef4444" for v in grouped["Delta"]],
        ))
        st.plotly_chart(plotly_dark_layout(fig_d, "Net Delta Exposure by Ticker", "Delta"), use_container_width=True)
    with c_b:
        fig_v = go.Figure(go.Bar(
            x=grouped["Ticker"], y=grouped["Vega"],
            marker_color="#8b5cf6",
        ))
        st.plotly_chart(plotly_dark_layout(fig_v, "Net Vega Exposure by Ticker (1%)", "USD ($)"), use_container_width=True)

if run_feed:
    time.sleep(tick_interval)
    st.rerun()