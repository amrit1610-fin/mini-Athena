# Store ticker names and other constants to maintain clean variables

RISK_FREE_RATE = 0.045
DEFAULT_TICK_INTERVAL = 1.0

# Institutional Book Definition
# expiry_index: 0 = nearest available expiry, 1 = second nearest, etc.
# strike_pct:   1.00 = ATM, 1.05 = 5% above spot, 0.95 = 5% below spot
PORTFOLIO_CONFIG = [
    {"ticker": "AAPL", "type": "Call", "qty":  100.0, "expiry_index": 1, "strike_pct": 1.00},
    {"ticker": "AAPL", "type": "Put",  "qty":  -50.0, "expiry_index": 1, "strike_pct": 0.95},
    {"ticker": "NVDA", "type": "Call", "qty":   75.0, "expiry_index": 1, "strike_pct": 1.05},
    {"ticker": "NVDA", "type": "Put",  "qty":   50.0, "expiry_index": 2, "strike_pct": 0.95},
    {"ticker": "MSFT", "type": "Call", "qty":  100.0, "expiry_index": 1, "strike_pct": 1.00},
    {"ticker": "TSLA", "type": "Put",  "qty":  -40.0, "expiry_index": 1, "strike_pct": 0.92},
]