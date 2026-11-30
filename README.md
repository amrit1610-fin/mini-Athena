# Athena-Inspired Reactive Options Pricing Engine

A low-latency, event-driven options pricing and portfolio risk engine combining **Python DAG orchestration** with a **compiled C++17 pricing kernel (Pybind11)**. Inspired by institutional risk systems (such as J.P. Morgan's Athena), the engine uses dirty-flag lazy evaluation and $O(k)$ incremental aggregation to eliminate redundant recalculations during high-frequency market ticks.


---

## Architecture

The engine separates **dependency orchestration (Python)** from **compute-intensive math (C++17)** using an Active/Passive node pattern:

```text
  [MarketDataNode: AAPL Spot] ──┐
  [MarketDataNode: Vol / Rate] ─┼─▶ [CalculationNode: C++17 Black-Scholes] (Active / Heavy)
                                │        │
                                │        ├──▶ [Extractor: Price * Qty] ──▶ [PortfolioRiskNode: NPV]
                                │        ├──▶ [Extractor: Delta * Qty] ──▶ [PortfolioRiskNode: Delta]
                                │        ├──▶ [Extractor: Gamma * Qty] ──▶ [PortfolioRiskNode: Gamma]
                                │        ├──▶ [Extractor: Vega  * Qty] ──▶ [PortfolioRiskNode: Vega]
                                │        ├──▶ [Extractor: Theta * Qty] ──▶ [PortfolioRiskNode: Theta]
                                │        └──▶ [Extractor: Rho   * Qty] ──▶ [PortfolioRiskNode: Rho]
                                │                                                ▲
  [MarketDataNode: NVDA Spot] ──┴─▶ [Cached / Clean Branch (0 C++ Calls)] ───────┘
```

### Core Engineering Highlights
* **C++17 Pricing Kernel (`cpp_math/`):** Single-pass Black-Scholes implementation computing theoretical price and all five Greeks ($\Delta, \Gamma, \mathcal{V}, \Theta, \rho$) simultaneously into a cache-friendly 48-byte `OptionMetrics` struct. Compiled with `-O3 -march=native` (or `/O2` on MSVC) and `py::gil_scoped_release` for lock-free execution.
* **Dirty-Flag Lazy Evaluation (`dag_engine/node.py`):** Market data updates propagate dirty flags strictly along affected downstream branches. Clean nodes return cached values in $O(1)$ time with zero C++ invocations.
* **$O(k)$ Incremental Risk Aggregation (`dag_engine/portfolio.py`):** `PortfolioRiskNode` tracks only the $k$ dirty child positions per tick and updates portfolio totals via $\text{Total}_{\text{new}} = \text{Total}_{\text{old}} + (\text{val}_{\text{new}} - \text{val}_{\text{old}})$, eliminating $O(N)$ Python summation loops.
* **Live Risk Terminal (`app.py`):** Auto-hydrates a multi-asset options book from `constants.py` using live `yfinance` chains, featuring tick-over-tick KPI deltas, Plotly NPV/latency telemetry (with P95 tracking), and a real-time Graphviz DAG topology viewer.

---

## Performance Benchmark

Evaluated on a **500-option portfolio** (50 underlyings $\times$ 10 options) across **10,000 pre-generated Geometric Brownian Motion (GBM) ticks**, comparing a Naive Procedural Engine against the Reactive DAG Engine (both calling the identical compiled C++17 kernel):

| Metric | Naive Procedural (C++) | Reactive DAG (C++) |
| :--- | :---: | :---: |
| **Total Time (ms)** | 29,714.48 | 8,547.39 |
| **Mean Tick Latency (µs)** | 2,971.45 | 854.74 |
| **P50 Latency (µs)** | 2,433.40 | 787.20 |
| **P95 Latency (µs)** | 5,246.70 | 1,298.10 |
| **P99 Latency (µs)** | 5,948.10 | 1,569.20 |
| **Total C++ Calls** | 5,000,000 | 100,000 |
| **Compute Reduction** | — | **98.0% fewer C++ calls** |
| **NPV Verification Diff** | — | **1.46e-11 (PASSED)** |

*(Update the Reactive DAG column above after re-running `python benchmark.py` with the $O(k)$ incremental `PortfolioRiskNode` enabled.)*

---

## Design Decisions

* **Closed-Form $O(1)$ Kernel:** Uses analytical European Black-Scholes to isolate and benchmark pure DAG propagation and incremental aggregation overhead. Desk-standard scaling is applied directly in C++ (Vega and Rho per 1% move; Theta per 1 calendar day).
* **No `-ffast-math`:** Intentionally omitted during compilation to preserve strict IEEE 754 floating-point compliance and edge-case guards ($T \le 0$).
* **Config-Driven Hydration:** Positions are defined declaratively in `constants.py` rather than manual UI entry, matching institutional book-loading workflows.

---

## Project Structure

```text
reactive_pricing_engine/
├── cpp_math/
│   ├── black_scholes.hpp     # OptionType, OptionMetrics, and kernel declarations
│   ├── black_scholes.cpp     # C++17 single-pass Black-Scholes & Greeks
│   └── bindings.cpp          # Pybind11 bindings with GIL release
├── dag_engine/
│   ├── node.py               # Node, MarketDataNode, CalculationNode (dirty-flag logic)
│   ├── instruments.py        # EuropeanOption (1 C++ node + 6 extractor nodes)
│   └── portfolio.py          # O(k) PortfolioRiskNode & PortfolioBook treetops
├── simulation/
│   └── market_sim.py         # Pre-generated GBM market-tick stream
├── constants.py              # Declarative portfolio book configuration
├── setup.py                  # C++17 Pybind11 build script (-O3 / /O2)
├── benchmark.py              # Naive vs. Reactive DAG latency benchmark
└── app.py                    # Streamlit + Plotly live trading terminal
```

---

## Quickstart

### 1. Install Dependencies
```bash
pip install pybind11 streamlit yfinance pandas plotly
```

### 2. Compile the C++17 Extension
```bash
python setup.py build_ext --inplace
```

### 3. Run the Latency Benchmark
```bash
python benchmark.py
```

### 4. Launch the Live Dashboard
```bash
streamlit run app.py
```
Toggle **Stream Live Ticks** in the sidebar and choose between **Simulated Live (GBM)** (for after-hours testing) or **Live yfinance Poll** (during market hours).