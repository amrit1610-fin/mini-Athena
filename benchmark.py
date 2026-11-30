# Benchmark the performance of our DAG-engine against Naive for-loop engine

import time
import random
from typing import Dict, List, Tuple

import pricing_engine
from dag_engine.node import MarketDataNode
from dag_engine.instruments import EuropeanOption
from dag_engine.portfolio import PortfolioBook
from simulation.market_sim import GBMMarketSimulator


# --- Configuration ---
NUM_UNDERLYINGS = 50
OPTIONS_PER_UNDERLYING = 10   # 500 total options
NUM_TICKS = 10_000


def build_portfolio_specs(seed: int = 42):
    """Creates identical option specifications for both engines."""
    rng = random.Random(seed)
    initial_spots: Dict[str, float] = {}
    specs: List[dict] = []

    for i in range(NUM_UNDERLYINGS):
        ticker = f"STK_{i:02d}"
        spot = rng.uniform(50.0, 500.0)
        initial_spots[ticker] = spot

        for j in range(OPTIONS_PER_UNDERLYING):
            specs.append({
                "name": f"{ticker}_OPT_{j}",
                "ticker": ticker,
                "K": spot * rng.uniform(0.85, 1.15),
                "T": rng.uniform(15.0, 365.0) / 365.0,
                "r": 0.05,
                "sigma": rng.uniform(0.15, 0.50),
                "type": pricing_engine.OptionType.Call if j % 2 == 0 else pricing_engine.OptionType.Put,
                "qty": rng.choice([-100.0, -50.0, 50.0, 100.0]),
            })
    return initial_spots, specs


def run_naive_engine(
    initial_spots: Dict[str, float],
    specs: List[dict],
    ticks: List[Tuple[str, float]],
) -> Tuple[List[int], Dict[str, float], int]:
    """Recalculates every option in the book on every market tick."""
    spots = dict(initial_spots)
    latencies_ns: List[int] = []
    cpp_calls = 0
    snapshot = {}

    for ticker, new_spot in ticks:
        t0 = time.perf_counter_ns()

        spots[ticker] = new_spot
        npv = delta = gamma = vega = theta = rho = 0.0

        for opt in specs:
            m = pricing_engine.calculate_black_scholes(
                spots[opt["ticker"]],
                opt["K"],
                opt["T"],
                opt["r"],
                opt["sigma"],
                opt["type"],
            )
            q = opt["qty"]
            npv   += m.price * q
            delta += m.delta * q
            gamma += m.gamma * q
            vega  += m.vega  * q
            theta += m.theta * q
            rho   += m.rho   * q
            cpp_calls += 1

        snapshot = {"NPV": npv, "Delta": delta, "Gamma": gamma, "Vega": vega, "Theta": theta, "Rho": rho}
        latencies_ns.append(time.perf_counter_ns() - t0)

    return latencies_ns, snapshot, cpp_calls


def run_dag_engine(
    initial_spots: Dict[str, float],
    specs: List[dict],
    ticks: List[Tuple[str, float]],
) -> Tuple[List[int], Dict[str, float], int]:
    """Updates only the single dirty MarketDataNode and lazily evaluates affected branches."""
    rate_node = MarketDataNode("RiskFreeRate", 0.05)
    spot_nodes = {t: MarketDataNode(f"{t}_Spot", s) for t, s in initial_spots.items()}
    book = PortfolioBook("Benchmark_Book")

    for opt in specs:
        option = EuropeanOption(
            name=opt["name"],
            spot_node=spot_nodes[opt["ticker"]],
            strike_node=MarketDataNode(f"{opt['name']}_K", opt["K"]),
            time_node=MarketDataNode(f"{opt['name']}_T", opt["T"]),
            rate_node=rate_node,
            vol_node=MarketDataNode(f"{opt['name']}_Vol", opt["sigma"]),
            option_type=opt["type"],
            quantity=opt["qty"],
        )
        book.add_option(option)

    # Warm-up: initial full valuation before tick replay
    book.get_snapshot()
    latencies_ns: List[int] = []
    snapshot = {}

    for ticker, new_spot in ticks:
        t0 = time.perf_counter_ns()
        spot_nodes[ticker].update_value(new_spot)
        snapshot = book.get_snapshot()
        latencies_ns.append(time.perf_counter_ns() - t0)

    # Subtract the 1 warm-up eval per option so we count tick-replay evals only
    total_cpp_calls = sum(pos.pricer_node.eval_count - 1 for pos in book.positions)
    return latencies_ns, snapshot, total_cpp_calls


def percentile_us(sorted_ns: List[int], p: float) -> float:
    idx = min(int(len(sorted_ns) * p), len(sorted_ns) - 1)
    return sorted_ns[idx] / 1_000.0


def main():
    print(f"Building portfolio: {NUM_UNDERLYINGS} underlyings x {OPTIONS_PER_UNDERLYING} options = {NUM_UNDERLYINGS * OPTIONS_PER_UNDERLYING} options")
    initial_spots, specs = build_portfolio_specs()

    print(f"Pre-generating {NUM_TICKS:,} GBM market ticks...")
    sim = GBMMarketSimulator(initial_spots)
    ticks = sim.generate_ticks(NUM_TICKS)

    print("Running Naive Procedural Engine (C++)...")
    naive_ns, naive_snap, naive_calls = run_naive_engine(initial_spots, specs, ticks)

    print("Running Reactive DAG Engine (C++)...")
    dag_ns, dag_snap, dag_calls = run_dag_engine(initial_spots, specs, ticks)

    # Verify exact mathematical equivalence
    npv_diff = abs(naive_snap["NPV"] - dag_snap["NPV"])
    assert npv_diff < 1e-6, f"NPV mismatch! Naive={naive_snap['NPV']}, DAG={dag_snap['NPV']}"

    naive_sorted = sorted(naive_ns)
    dag_sorted = sorted(dag_ns)
    naive_total_ms = sum(naive_ns) / 1e6
    dag_total_ms = sum(dag_ns) / 1e6

    print("\n================ BENCHMARK RESULTS ================")
    print(f"{'Metric':<24} | {'Naive Engine':>14} | {'Reactive DAG':>14}")
    print("-" * 58)
    print(f"{'Total Time (ms)':<24} | {naive_total_ms:>14.2f} | {dag_total_ms:>14.2f}")
    print(f"{'Mean Latency (us)':<24} | {sum(naive_ns)/NUM_TICKS/1e3:>14.2f} | {sum(dag_ns)/NUM_TICKS/1e3:>14.2f}")
    print(f"{'P50 Latency (us)':<24} | {percentile_us(naive_sorted, 0.50):>14.2f} | {percentile_us(dag_sorted, 0.50):>14.2f}")
    print(f"{'P95 Latency (us)':<24} | {percentile_us(naive_sorted, 0.95):>14.2f} | {percentile_us(dag_sorted, 0.95):>14.2f}")
    print(f"{'P99 Latency (us)':<24} | {percentile_us(naive_sorted, 0.99):>14.2f} | {percentile_us(dag_sorted, 0.99):>14.2f}")
    print(f"{'Total C++ Calls':<24} | {naive_calls:>14,} | {dag_calls:>14,}")
    print("-" * 58)
    print(f"Speedup Factor:      {naive_total_ms / dag_total_ms:.2f}x faster")
    print(f"Compute Reduction:   {(1 - dag_calls / naive_calls) * 100:.1f}% fewer C++ calls")
    print(f"NPV Verification:    PASSED (diff = {npv_diff:.2e})")


if __name__ == "__main__":
    main()