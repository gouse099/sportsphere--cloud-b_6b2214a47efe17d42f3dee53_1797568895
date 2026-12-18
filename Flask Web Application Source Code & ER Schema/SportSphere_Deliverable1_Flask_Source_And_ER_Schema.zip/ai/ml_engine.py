"""SportSphere AI & Machine Learning Engine (pandas + scikit-learn).

Provides:
A. Event Recommendation System (TF-IDF + Cosine Similarity + user history/interests)
B. Attendance Prediction (RandomForestRegressor trained on labeled demo dataset)
C. Event Popularity Analysis (pandas real-time aggregation)
D. Smart Event Search (multi-criteria filtering + relevance ranking)
E. Fraud / Anomaly Detection (IsolationForest + behavioral rules)
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest, RandomForestRegressor
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.model_selection import train_test_split

from ai.sample_dataset import DATASET_LABEL, SPORTS, generate_sample_datasets

TIER1_CITIES = {"mumbai", "bengaluru", "bangalore", "hyderabad", "new delhi", "delhi", "chennai", "pune"}


class SportSphereMLEngine:
    """Encapsulates ML models and analytics pipelines with transparent data-source disclosures."""

    def __init__(self, data_dir: Optional[str] = None):
        self.data_dir = data_dir or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
        self.events_csv, self.bookings_csv = generate_sample_datasets(self.data_dir)
        self.sport_to_idx = {s.lower(): i for i, s in enumerate(SPORTS)}

        self.attendance_model: Optional[RandomForestRegressor] = None
        self.attendance_metrics: Dict[str, Any] = {}
        self.fraud_model: Optional[IsolationForest] = None
        self._train_demo_models()

    def _train_demo_models(self) -> None:
        """Train demonstration models on clearly labeled synthetic datasets."""
        df_events = pd.read_csv(self.events_csv)
        df_events["sport_code"] = df_events["sport"].str.lower().map(self.sport_to_idx).fillna(len(SPORTS) - 1)
        feature_cols = ["sport_code", "is_tier1_city", "total_capacity", "avg_ticket_price", "is_weekend", "featured", "days_promoted"]
        X = df_events[feature_cols]
        y = df_events["actual_attendance"]

        X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)
        rf = RandomForestRegressor(n_estimators=80, max_depth=8, random_state=42)
        rf.fit(X_train, y_train)
        preds = rf.predict(X_test)

        self.attendance_model = rf
        self.attendance_metrics = {
            "model_name": "RandomForestRegressor (scikit-learn)",
            "training_rows": int(len(df_events)),
            "data_source": DATASET_LABEL,
            "is_synthetic_demo_data": True,
            "validation_mae": round(float(mean_absolute_error(y_test, preds)), 2),
            "validation_r2": round(float(r2_score(y_test, preds)), 3),
        }

        df_bkg = pd.read_csv(self.bookings_csv)
        X_fraud = df_bkg[["quantity", "total_amount", "bookings_in_15m", "failed_payment_attempts"]]
        iso = IsolationForest(contamination=0.08, random_state=42)
        iso.fit(X_fraud)
        self.fraud_model = iso

    @staticmethod
    def _event_min_price(event: Dict[str, Any]) -> float:
        tiers = event.get("tiers", {})
        prices = [float(t.get("price", 0.0)) for t in tiers.values() if float(t.get("price", 0.0)) >= 0]
        return min(prices) if prices else 0.0

    @staticmethod
    def _event_avg_price(event: Dict[str, Any]) -> float:
        tiers = event.get("tiers", {})
        prices = [float(t.get("price", 0.0)) for t in tiers.values()]
        return round(sum(prices) / len(prices), 2) if prices else 999.0

    # ------------------------------------------------------------------
    # A. Event Recommendation System (TF-IDF + Cosine Similarity)
    # ------------------------------------------------------------------
    def recommend_events(
        self,
        user: Optional[Dict[str, Any]],
        events: List[Dict[str, Any]],
        user_tickets: List[Dict[str, Any]],
        top_n: int = 4,
    ) -> List[Dict[str, Any]]:
        """Recommend sports events based on user interests, city, and booking history."""
        open_events = [e for e in events if e.get("status") in ("approved", "live") and int(e.get("available_tickets", 0)) > 0]
        if not open_events:
            return []

        booked_event_ids = {t.get("event_id") for t in user_tickets if t.get("status") != "cancelled"}
        fav_sports = [s.strip() for s in (user or {}).get("favorite_sports", []) if s]
        user_city = ((user or {}).get("city") or "").strip().lower()
        booked_sports = [t.get("sport", "") for t in user_tickets if t.get("status") != "cancelled" and t.get("sport")]

        profile_tokens = []
        profile_tokens.extend(fav_sports * 3)
        profile_tokens.extend(booked_sports * 2)
        if user_city:
            profile_tokens.append(user_city)

        # Cold-start: rank by popularity + featured if user has no interests or history
        if not profile_tokens:
            ranked = sorted(
                open_events,
                key=lambda e: (
                    1 if e.get("featured") else 0,
                    int(e.get("tickets_sold", 0)),
                    1 if e.get("status") == "live" else 0,
                ),
                reverse=True,
            )
            results = []
            for evt in ranked[:top_n]:
                item = dict(evt)
                item["ai_score"] = round(min(98.0, 70.0 + int(evt.get("tickets_sold", 0)) * 2.5), 1)
                item["ai_reason"] = "Trending event across SportSphere"
                results.append(item)
            return results

        profile_doc = " ".join(profile_tokens)
        event_docs = [
            f"{e.get('sport', '')} {e.get('title', '')} {e.get('teams', '')} {e.get('city', '')} {e.get('description', '')}"
            for e in open_events
        ]

        vectorizer = TfidfVectorizer(stop_words="english")
        matrix = vectorizer.fit_transform([profile_doc] + event_docs)
        sims = cosine_similarity(matrix[0:1], matrix[1:]).flatten()

        scored = []
        fav_lower = {s.lower() for s in fav_sports}
        booked_sports_lower = {s.lower() for s in booked_sports}

        for idx, evt in enumerate(open_events):
            sim = float(sims[idx])
            sport_l = (evt.get("sport") or "").lower()
            city_l = (evt.get("city") or "").lower()

            bonus = 0.0
            reasons = []
            if sport_l in fav_lower:
                bonus += 0.35
                reasons.append(f"Matches your favourite sport ({evt.get('sport')})")
            if sport_l in booked_sports_lower:
                bonus += 0.25
                reasons.append(f"Based on your {evt.get('sport')} bookings")
            if user_city and user_city in city_l:
                bonus += 0.20
                reasons.append(f"Happening in {evt.get('city')}")
            if evt["event_id"] in booked_event_ids:
                bonus -= 0.15  # mildly de-prioritize already-booked events to encourage discovery

            final_score = max(0.0, sim + bonus)
            if not reasons:
                reasons.append("Recommended by AI content similarity")

            item = dict(evt)
            item["ai_score"] = round(min(99.0, max(55.0, final_score * 100.0 + 48.0)), 1)
            item["ai_reason"] = reasons[0]
            scored.append((final_score, int(evt.get("tickets_sold", 0)), item))

        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [item for _, _, item in scored[:top_n]]

    # ------------------------------------------------------------------
    # B. Attendance Prediction (RandomForestRegressor)
    # ------------------------------------------------------------------
    def predict_attendance(self, event: Dict[str, Any]) -> Dict[str, Any]:
        """Predict expected event attendance using RandomForestRegressor + live velocity blend."""
        cap = max(1, int(event.get("total_capacity", 100)))
        sold = int(event.get("tickets_sold", 0))
        sport_l = (event.get("sport") or "other").strip().lower()
        sport_code = self.sport_to_idx.get(sport_l, len(SPORTS) - 1)
        city_l = (event.get("city") or "").strip().lower()
        is_tier1 = 1 if any(c in city_l for c in TIER1_CITIES) else 0
        avg_price = self._event_avg_price(event)

        is_weekend = 0
        days_until = 14
        try:
            dt = datetime.strptime(str(event.get("event_date", "")), "%Y-%m-%d")
            is_weekend = 1 if dt.weekday() >= 4 else 0
            days_until = max(1, (dt.date() - datetime.now(timezone.utc).date()).days)
        except Exception:
            pass

        X_row = pd.DataFrame(
            [
                {
                    "sport_code": sport_code,
                    "is_tier1_city": is_tier1,
                    "total_capacity": cap,
                    "avg_ticket_price": avg_price,
                    "is_weekend": is_weekend,
                    "featured": 1 if event.get("featured") else 0,
                    "days_promoted": min(45, days_until),
                }
            ]
        )

        raw_pred = float(self.attendance_model.predict(X_row)[0]) if self.attendance_model else cap * 0.65
        predicted_attendance = int(round(max(sold, min(cap, raw_pred))))
        predicted_pct = round((predicted_attendance / cap) * 100.0, 1)

        return {
            "event_id": event.get("event_id"),
            "title": event.get("title"),
            "sport": event.get("sport"),
            "total_capacity": cap,
            "current_sold": sold,
            "predicted_attendance": predicted_attendance,
            "predicted_occupancy_pct": predicted_pct,
            "demand_tier": "High Demand" if predicted_pct >= 75 else ("Moderate" if predicted_pct >= 50 else "Developing"),
            "model_info": self.attendance_metrics,
        }

    # ------------------------------------------------------------------
    # C. Event Popularity Analysis (pandas)
    # ------------------------------------------------------------------
    def analyze_popularity(self, events: List[Dict[str, Any]], tickets: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Compute real-time sport & event popularity analytics directly from database records."""
        if not events:
            return {"sports_ranking": [], "top_events": [], "total_records_analyzed": 0}

        event_rows = []
        for e in events:
            cap = max(1, int(e.get("total_capacity", 1)))
            sold = int(e.get("tickets_sold", 0))
            event_rows.append(
                {
                    "event_id": e.get("event_id"),
                    "title": e.get("title"),
                    "sport": e.get("sport", "Other"),
                    "city": e.get("city", ""),
                    "tickets_sold": sold,
                    "capacity": cap,
                    "occupancy_pct": round((sold / cap) * 100.0, 1),
                    "revenue": round(float(e.get("revenue", 0.0)), 2),
                    "status": e.get("status"),
                }
            )

        df = pd.DataFrame(event_rows)
        sport_grp = (
            df.groupby("sport", as_index=False)
            .agg(
                event_count=("event_id", "count"),
                tickets_sold=("tickets_sold", "sum"),
                total_capacity=("capacity", "sum"),
                revenue=("revenue", "sum"),
            )
            .sort_values(by=["tickets_sold", "revenue", "event_count"], ascending=False)
        )
        sport_grp["avg_occupancy_pct"] = np.where(
            sport_grp["total_capacity"] > 0,
            np.round((sport_grp["tickets_sold"] / sport_grp["total_capacity"]) * 100.0, 1),
            0.0,
        )

        df["popularity_score"] = np.round(df["tickets_sold"] * 2.0 + df["occupancy_pct"] * 0.8 + (df["revenue"] / 500.0), 1)
        top_events = df.sort_values(by=["popularity_score", "tickets_sold"], ascending=False).head(6)

        return {
            "sports_ranking": sport_grp.to_dict(orient="records"),
            "top_events": top_events.to_dict(orient="records"),
            "total_records_analyzed": int(len(df)),
            "data_source": "Live SportSphere Database Records",
        }

    # ------------------------------------------------------------------
    # D. Smart Event Search
    # ------------------------------------------------------------------
    def smart_search(
        self,
        events: List[Dict[str, Any]],
        sport: str = "",
        location: str = "",
        date_from: str = "",
        date_to: str = "",
        max_price: Optional[float] = None,
        query: str = "",
    ) -> List[Dict[str, Any]]:
        """Filter and relevance-rank events by sport, location, date range, max price, and keyword."""
        sport_q = (sport or "").strip().lower()
        loc_q = (location or "").strip().lower()
        kw_q = (query or "").strip().lower()

        filtered = []
        for evt in events:
            if sport_q and evt.get("sport", "").strip().lower() != sport_q:
                continue
            if loc_q:
                hay = f"{evt.get('city', '')} {evt.get('venue', '')}".lower()
                if loc_q not in hay:
                    continue
            evt_date = str(evt.get("event_date", ""))
            if date_from and evt_date and evt_date < date_from:
                continue
            if date_to and evt_date and evt_date > date_to:
                continue

            min_p = self._event_min_price(evt)
            if max_price is not None and max_price > 0 and min_p > max_price:
                continue

            relevance = 0
            if kw_q:
                title_l = evt.get("title", "").lower()
                teams_l = evt.get("teams", "").lower()
                sport_l = evt.get("sport", "").lower()
                desc_l = evt.get("description", "").lower()
                city_l = evt.get("city", "").lower()
                venue_l = evt.get("venue", "").lower()
                combined = f"{title_l} {teams_l} {sport_l} {desc_l} {city_l} {venue_l}"
                if kw_q not in combined:
                    continue
                if kw_q in title_l:
                    relevance += 5
                if kw_q in sport_l or kw_q in teams_l:
                    relevance += 3
                if kw_q in city_l or kw_q in venue_l:
                    relevance += 2

            enriched = dict(evt)
            enriched["min_price"] = min_p
            enriched["_relevance"] = relevance
            filtered.append(enriched)

        filtered.sort(
            key=lambda e: (-e["_relevance"], e.get("event_date", ""), -int(e.get("tickets_sold", 0)))
        )
        for e in filtered:
            e.pop("_relevance", None)
        return filtered

    # ------------------------------------------------------------------
    # E. Fraud & Anomaly Detection (IsolationForest + Behavioral Rules)
    # ------------------------------------------------------------------
    def detect_anomalies(
        self,
        tickets: List[Dict[str, Any]],
        payments: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Identify suspicious or unusual booking patterns for admin review."""
        active_tickets = [t for t in tickets if t.get("status") != "cancelled"]
        if not active_tickets:
            return []

        # Count failed payments per user
        failed_by_user: Dict[str, int] = {}
        for p in payments:
            if p.get("status") in ("failed", "cancelled"):
                uid = p.get("user_id", "")
                failed_by_user[uid] = failed_by_user.get(uid, 0) + 1

        # Count booking velocity per user within 15 minutes
        user_timestamps: Dict[str, List[datetime]] = {}
        for t in active_tickets:
            uid = t.get("user_id", "")
            try:
                ts = datetime.strptime(t.get("booked_at", ""), "%Y-%m-%dT%H:%M:%SZ")
                user_timestamps.setdefault(uid, []).append(ts)
            except Exception:
                pass

        flagged = []
        for t in active_tickets:
            uid = t.get("user_id", "")
            qty = int(t.get("quantity", 1))
            amt = float(t.get("total_price", 0.0))
            failed_cnt = failed_by_user.get(uid, 0)

            burst_cnt = 1
            try:
                ts = datetime.strptime(t.get("booked_at", ""), "%Y-%m-%dT%H:%M:%SZ")
                burst_cnt = sum(1 for other in user_timestamps.get(uid, []) if abs((ts - other).total_seconds()) <= 900)
            except Exception:
                pass

            reasons = []
            if qty >= 8:
                reasons.append(f"High ticket quantity ({qty} seats in single order)")
            if burst_cnt >= 3:
                reasons.append(f"Rapid velocity ({burst_cnt} bookings within 15 mins)")
            if failed_cnt >= 2:
                reasons.append(f"Multiple failed payment attempts ({failed_cnt})")
            if amt >= 25000:
                reasons.append(f"High-value order (INR {amt:.0f})")

            ml_anomaly = False
            if self.fraud_model is not None:
                row = pd.DataFrame(
                    [
                        {
                            "quantity": qty,
                            "total_amount": amt,
                            "bookings_in_15m": burst_cnt,
                            "failed_payment_attempts": failed_cnt,
                        }
                    ]
                )
                pred = int(self.fraud_model.predict(row)[0])
                if pred == -1:
                    ml_anomaly = True
                    if not reasons:
                        reasons.append("Flagged by IsolationForest outlier score")

            if ml_anomaly or reasons:
                risk_level = "HIGH" if (len(reasons) >= 2 or (ml_anomaly and qty >= 6)) else "MEDIUM"
                flagged.append(
                    {
                        "ticket_id": t.get("ticket_id"),
                        "ticket_code": t.get("ticket_code"),
                        "user_name": t.get("user_name"),
                        "user_email": t.get("user_email"),
                        "event_title": t.get("event_title"),
                        "quantity": qty,
                        "total_price": amt,
                        "risk_level": risk_level,
                        "ml_outlier": ml_anomaly,
                        "reasons": reasons,
                        "booked_at": t.get("booked_at"),
                    }
                )

        return flagged[:20]
