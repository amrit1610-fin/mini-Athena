# A simple market simulator using GBM for benchmarking

import math
import random
from typing import Dict, List, Tuple


class GBMMarketSimulator:
    """
    Pre-generates a deterministic stream of (ticker, new_spot) ticks
    using Geometric Brownian Motion.
    """
    def __init__(
        self,
        initial_spots: Dict[str, float],
        mu: float = 0.05,
        sigma: float = 0.25,
        dt: float = 1.0 / (252 * 6.5 * 3600),  # 1-second trading tick
        seed: int = 42,
    ):
        self.spots = dict(initial_spots)
        self.tickers = list(initial_spots.keys())
        self.drift = (mu - 0.5 * sigma * sigma) * dt
        self.vol_sqrt_dt = sigma * math.sqrt(dt)
        self.rng = random.Random(seed)

    def generate_ticks(self, num_ticks: int) -> List[Tuple[str, float]]:
        """Pre-generates all ticks in memory before benchmarking begins."""
        ticks: List[Tuple[str, float]] = []
        for _ in range(num_ticks):
            ticker = self.rng.choice(self.tickers)
            z = self.rng.gauss(0.0, 1.0)
            new_spot = self.spots[ticker] * math.exp(self.drift + self.vol_sqrt_dt * z)
            self.spots[ticker] = new_spot
            ticks.append((ticker, new_spot))
        return ticks