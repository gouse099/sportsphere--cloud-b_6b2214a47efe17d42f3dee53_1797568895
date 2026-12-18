"""Sample synthetic datasets for SportSphere B.Tech AIML demonstration.

IMPORTANT:
These datasets are clearly labeled synthetic demonstration datasets used to train
the Attendance Prediction (RandomForestRegressor) and Fraud Detection (IsolationForest)
models when sufficient live production history is not yet accumulated.
"""

from __future__ import annotations

import os
import random
from typing import Tuple

import pandas as pd

DATASET_LABEL = "DEMO_SYNTHETIC_DATASET (B.Tech AIML Demonstration)"

SPORTS = [
    "Cricket",
    "Football",
    "Basketball",
    "Volleyball",
    "Badminton",
    "Tennis",
    "Kabaddi",
    "Athletics",
    "Other",
]

CITIES = ["Mumbai", "Bengaluru", "Hyderabad", "New Delhi", "Chennai", "Pune", "Kochi", "Kolkata"]


def generate_sample_datasets(data_dir: str, force: bool = False) -> Tuple[str, str]:
    """Generate and persist deterministic synthetic CSV datasets for ML training & demonstration."""
    os.makedirs(data_dir, exist_ok=True)
    events_csv = os.path.join(data_dir, "sample_historical_events.csv")
    bookings_csv = os.path.join(data_dir, "sample_booking_anomalies.csv")

    if not force and os.path.isfile(events_csv) and os.path.isfile(bookings_csv):
        return events_csv, bookings_csv

    rng = random.Random(42)

    # 1. Synthetic Historical Events Dataset (120 rows)
    sport_base_demand = {
        "Cricket": 0.88,
        "Football": 0.82,
        "Kabaddi": 0.78,
        "Basketball": 0.72,
        "Badminton": 0.68,
        "Tennis": 0.64,
        "Volleyball": 0.58,
        "Athletics": 0.55,
        "Other": 0.60,
    }
    tier1_cities = {"Mumbai", "Bengaluru", "Hyderabad", "New Delhi"}

    event_rows = []
    for idx in range(120):
        sport = SPORTS[idx % len(SPORTS)]
        city = CITIES[(idx * 3) % len(CITIES)]
        capacity = rng.choice([250, 300, 350, 400, 500, 600])
        avg_price = round(rng.uniform(700, 4500), 2)
        is_weekend = 1 if (idx % 7 in (5, 6)) else 0
        featured = 1 if (idx % 5 == 0) else 0
        lead_days = rng.randint(5, 45)

        demand = sport_base_demand[sport]
        if city in tier1_cities:
            demand += 0.06
        if is_weekend:
            demand += 0.07
        if featured:
            demand += 0.05
        # Higher average price mildly dampens fill rate
        demand -= max(0.0, (avg_price - 2200) / 15000.0)
        demand += rng.uniform(-0.08, 0.08)
        fill_rate = max(0.25, min(0.98, demand))
        actual_attendance = int(round(capacity * fill_rate))

        event_rows.append(
            {
                "dataset_source": DATASET_LABEL,
                "sample_event_id": f"hist_evt_{idx + 1:03d}",
                "sport": sport,
                "city": city,
                "is_tier1_city": 1 if city in tier1_cities else 0,
                "total_capacity": capacity,
                "avg_ticket_price": avg_price,
                "is_weekend": is_weekend,
                "featured": featured,
                "days_promoted": lead_days,
                "actual_attendance": actual_attendance,
            }
        )

    pd.DataFrame(event_rows).to_csv(events_csv, index=False)

    # 2. Synthetic Booking Patterns Dataset for Anomaly / Fraud Detection (150 rows)
    booking_rows = []
    for idx in range(150):
        is_anomaly = idx >= 138  # 12 synthetic suspicious samples
        if not is_anomaly:
            qty = rng.choices([1, 2, 3, 4, 5], weights=[35, 35, 15, 10, 5])[0]
            amount = round(qty * rng.uniform(600, 3200), 2)
            recent_bookings_15m = rng.choices([1, 2], weights=[88, 12])[0]
            failed_attempts = rng.choices([0, 1], weights=[92, 8])[0]
        else:
            qty = rng.choice([8, 9, 10])
            amount = round(qty * rng.uniform(4000, 8999), 2)
            recent_bookings_15m = rng.randint(4, 9)
            failed_attempts = rng.randint(2, 5)

        booking_rows.append(
            {
                "dataset_source": DATASET_LABEL,
                "sample_booking_id": f"hist_bkg_{idx + 1:03d}",
                "quantity": qty,
                "total_amount": amount,
                "bookings_in_15m": recent_bookings_15m,
                "failed_payment_attempts": failed_attempts,
                "is_synthetic_anomaly": int(is_anomaly),
            }
        )

    pd.DataFrame(booking_rows).to_csv(bookings_csv, index=False)
    return events_csv, bookings_csv
