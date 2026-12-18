"""Seeds realistic demo users, sports events across all supported categories, payments, and bookings."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from werkzeug.security import generate_password_hash

from sportsphere.services.sns_service import SNSService
from sportsphere.services.storage import BaseRepository


def _future_date(days_ahead: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days_ahead)).strftime("%Y-%m-%d")


def seed_demo_data(repo: BaseRepository, sns: SNSService, email_svc=None, pdf_dir: str | None = None) -> None:
    """Populate initial demo accounts, sports events, payments, and bookings if repository is empty."""
    if repo.list_users() or repo.list_events(include_all=True):
        return

    admin = repo.create_user(
        {
            "user_id": "usr_admin_01",
            "name": "Elena Vance",
            "email": "admin@sportsphere.io",
            "password_hash": generate_password_hash("Admin@123"),
            "role": "admin",
            "organization": "SportSphere Cloud Ops",
            "city": "Bengaluru",
            "favorite_sports": ["Cricket", "Football"],
            "status": "active",
        }
    )
    organizer = repo.create_user(
        {
            "user_id": "usr_org_01",
            "name": "Marcus Sterling",
            "email": "organizer@sportsphere.io",
            "password_hash": generate_password_hash("Organizer@123"),
            "role": "organizer",
            "organization": "Apex Global Sports",
            "city": "Mumbai",
            "favorite_sports": ["Football", "Basketball"],
            "status": "active",
        }
    )
    attendee = repo.create_user(
        {
            "user_id": "usr_fan_01",
            "name": "Alex Rivera",
            "email": "attendee@sportsphere.io",
            "password_hash": generate_password_hash("Attendee@123"),
            "role": "attendee",
            "organization": "",
            "city": "Hyderabad",
            "phone": "+91 98765 43210",
            "favorite_sports": ["Football", "Cricket", "Basketball"],
            "status": "active",
        }
    )

    sample_events = [
        {
            "event_id": "evt_champions_final",
            "title": "Continental Champions Cup Final",
            "sport": "Football",
            "teams": "Metro United FC vs. Real Horizon",
            "venue": "Apex National Stadium, Sector A",
            "city": "Mumbai",
            "event_date": _future_date(12),
            "event_time": "19:30",
            "registration_deadline": _future_date(11),
            "image_file": "football-stadium.jpg",
            "featured": True,
            "description": "High-stakes continental football showdown under the floodlights with live telemetry and digital QR gate entry.",
            "organizer_id": organizer["user_id"],
            "organizer_name": organizer["name"],
            "status": "live",
            "total_capacity": 500,
            "max_capacity": 500,
            "available_tickets": 500,
            "tiers": {
                "VIP": {"price": 4999.0, "total": 50, "available": 50, "sold": 0},
                "Premium": {"price": 2499.0, "total": 150, "available": 150, "sold": 0},
                "Standard": {"price": 999.0, "total": 300, "available": 300, "sold": 0},
            },
        },
        {
            "event_id": "evt_hoops_classic",
            "title": "All-Star Courtside Invitational",
            "sport": "Basketball",
            "teams": "East Coast Titans vs. Pacific Surge",
            "venue": "Skyline Indoor Dome",
            "city": "Bengaluru",
            "event_date": _future_date(18),
            "event_time": "20:00",
            "registration_deadline": _future_date(17),
            "image_file": "basketball-stadium.jpg",
            "featured": True,
            "description": "Premier pro-league basketball matchup featuring halftime slam-dunk showcase and courtside VIP hospitality.",
            "organizer_id": organizer["user_id"],
            "organizer_name": organizer["name"],
            "status": "approved",
            "total_capacity": 400,
            "max_capacity": 400,
            "available_tickets": 400,
            "tiers": {
                "VIP": {"price": 5999.0, "total": 40, "available": 40, "sold": 0},
                "Premium": {"price": 2799.0, "total": 120, "available": 120, "sold": 0},
                "Standard": {"price": 1199.0, "total": 240, "available": 240, "sold": 0},
            },
        },
        {
            "event_id": "evt_t20_derby",
            "title": "Premier T20 Night Derby",
            "sport": "Cricket",
            "teams": "Bayfront Strikers vs. Sunbelt Royals",
            "venue": "Emerald Oval Ground",
            "city": "Hyderabad",
            "event_date": _future_date(24),
            "event_time": "18:30",
            "registration_deadline": _future_date(23),
            "image_file": "cricket-stadium.jpg",
            "featured": True,
            "description": "Explosive T20 floodlit cricket clash with instant SNS innings alerts and pavilion hospitality.",
            "organizer_id": organizer["user_id"],
            "organizer_name": organizer["name"],
            "status": "approved",
            "total_capacity": 600,
            "max_capacity": 600,
            "available_tickets": 600,
            "tiers": {
                "VIP": {"price": 3999.0, "total": 60, "available": 60, "sold": 0},
                "Premium": {"price": 1999.0, "total": 180, "available": 180, "sold": 0},
                "Standard": {"price": 799.0, "total": 360, "available": 360, "sold": 0},
            },
        },
        {
            "event_id": "evt_grand_slam_open",
            "title": "Suncoast Grand Slam Semifinals",
            "sport": "Tennis",
            "teams": "Men's & Women's Singles Semifinal Session",
            "venue": "Center Court Pavilion",
            "city": "Chennai",
            "event_date": _future_date(30),
            "event_time": "14:00",
            "registration_deadline": _future_date(29),
            "image_file": "tennis-stadium.jpg",
            "featured": False,
            "description": "Back-to-back championship semifinal tennis matches on hard court with shaded baseline seating.",
            "organizer_id": organizer["user_id"],
            "organizer_name": organizer["name"],
            "status": "approved",
            "total_capacity": 320,
            "max_capacity": 320,
            "available_tickets": 320,
            "tiers": {
                "VIP": {"price": 5499.0, "total": 40, "available": 40, "sold": 0},
                "Premium": {"price": 2699.0, "total": 100, "available": 100, "sold": 0},
                "Standard": {"price": 1299.0, "total": 180, "available": 180, "sold": 0},
            },
        },
        {
            "event_id": "evt_shuttle_masters",
            "title": "National Badminton Super Series",
            "sport": "Badminton",
            "teams": "Top 8 Seeded Singles & Doubles",
            "venue": "Indira Gandhi Indoor Arena",
            "city": "New Delhi",
            "event_date": _future_date(15),
            "event_time": "17:00",
            "registration_deadline": _future_date(14),
            "image_file": "badminton-stadium.jpg",
            "featured": False,
            "description": "High-speed indoor shuttle rallies featuring Olympic medalists and acoustic court-side seating.",
            "organizer_id": organizer["user_id"],
            "organizer_name": organizer["name"],
            "status": "approved",
            "total_capacity": 280,
            "max_capacity": 280,
            "available_tickets": 280,
            "tiers": {
                "VIP": {"price": 2999.0, "total": 30, "available": 30, "sold": 0},
                "Premium": {"price": 1499.0, "total": 90, "available": 90, "sold": 0},
                "Standard": {"price": 599.0, "total": 160, "available": 160, "sold": 0},
            },
        },
        {
            "event_id": "evt_kabaddi_clash",
            "title": "Pro Kabaddi Southern Storm Night",
            "sport": "Kabaddi",
            "teams": "Deccan Bulls vs. Coastal Titans",
            "venue": "Gachibowli Indoor Stadium",
            "city": "Hyderabad",
            "event_date": _future_date(21),
            "event_time": "20:00",
            "registration_deadline": _future_date(20),
            "image_file": "events-banner.jpg",
            "featured": False,
            "description": "Electric mat-side Kabaddi rivalry night with thunderous arena lighting and instant replay screens.",
            "organizer_id": organizer["user_id"],
            "organizer_name": organizer["name"],
            "status": "approved",
            "total_capacity": 350,
            "max_capacity": 350,
            "available_tickets": 350,
            "tiers": {
                "VIP": {"price": 3499.0, "total": 40, "available": 40, "sold": 0},
                "Premium": {"price": 1799.0, "total": 110, "available": 110, "sold": 0},
                "Standard": {"price": 699.0, "total": 200, "available": 200, "sold": 0},
            },
        },
        {
            "event_id": "evt_volleyball_open",
            "title": "Prime Volleyball Beach & Arena Cup",
            "sport": "Volleyball",
            "teams": "Kochi Spikers vs. Ahmedabad Defenders",
            "venue": "Harbor Sports Complex",
            "city": "Kochi",
            "event_date": _future_date(27),
            "event_time": "18:00",
            "registration_deadline": _future_date(26),
            "image_file": "football-arena.jpg",
            "featured": False,
            "description": "Championship 5-set volleyball thriller with elevated panoramic court views.",
            "organizer_id": organizer["user_id"],
            "organizer_name": organizer["name"],
            "status": "approved",
            "total_capacity": 260,
            "max_capacity": 260,
            "available_tickets": 260,
            "tiers": {
                "VIP": {"price": 2499.0, "total": 30, "available": 30, "sold": 0},
                "Premium": {"price": 1299.0, "total": 80, "available": 80, "sold": 0},
                "Standard": {"price": 499.0, "total": 150, "available": 150, "sold": 0},
            },
        },
        {
            "event_id": "evt_track_finals",
            "title": "National Athletics Track & Field Finals",
            "sport": "Athletics",
            "teams": "100m Sprint, 4x400m Relay & Javelin Finals",
            "venue": "Olympic Track Arena",
            "city": "Pune",
            "event_date": _future_date(33),
            "event_time": "16:30",
            "registration_deadline": _future_date(32),
            "image_file": "athletics-stadium.jpg",
            "featured": False,
            "description": "Evening track and field championship meet featuring national record contenders.",
            "organizer_id": organizer["user_id"],
            "organizer_name": organizer["name"],
            "status": "approved",
            "total_capacity": 420,
            "max_capacity": 420,
            "available_tickets": 420,
            "tiers": {
                "VIP": {"price": 2999.0, "total": 40, "available": 40, "sold": 0},
                "Premium": {"price": 1499.0, "total": 130, "available": 130, "sold": 0},
                "Standard": {"price": 499.0, "total": 250, "available": 250, "sold": 0},
            },
        },
        {
            "event_id": "evt_apex_gp",
            "title": "Velocity Night Grand Prix Qualifying",
            "sport": "Other",
            "teams": "20 International Constructors",
            "venue": "Harbor Street Circuit",
            "city": "Mumbai",
            "event_date": _future_date(40),
            "event_time": "21:00",
            "registration_deadline": _future_date(39),
            "image_file": "hero-stadium.jpg",
            "featured": False,
            "description": "High-speed night street circuit qualifying session awaiting final admin track safety sign-off.",
            "organizer_id": organizer["user_id"],
            "organizer_name": organizer["name"],
            "status": "pending",
            "total_capacity": 450,
            "max_capacity": 450,
            "available_tickets": 450,
            "tiers": {
                "VIP": {"price": 8999.0, "total": 50, "available": 50, "sold": 0},
                "Premium": {"price": 4499.0, "total": 150, "available": 150, "sold": 0},
                "Standard": {"price": 1899.0, "total": 250, "available": 250, "sold": 0},
            },
        },
    ]

    for evt in sample_events:
        repo.create_event(evt)

    # Create sample payment + ticket bookings so live dashboards, analytics, and history are populated
    pay1 = repo.create_payment(
        {
            "payment_id": "pay_seed_01",
            "order_id": "ORD-SEED0001",
            "razorpay_order_id": "order_sim_seed01",
            "razorpay_payment_id": "pay_sim_seed01",
            "user_id": attendee["user_id"],
            "user_name": attendee["name"],
            "user_email": attendee["email"],
            "event_id": "evt_champions_final",
            "event_title": "Continental Champions Cup Final",
            "tier": "Premium",
            "quantity": 2,
            "seats": ["PRM-C3", "PRM-C4"],
            "amount_inr": 4998.0,
            "currency": "INR",
            "method": "RAZORPAY_TEST",
            "status": "captured",
        }
    )
    t1 = repo.book_tickets(
        user_id=attendee["user_id"],
        user_name=attendee["name"],
        user_email=attendee["email"],
        event_id="evt_champions_final",
        tier_name="Premium",
        quantity=2,
        seats=["PRM-C3", "PRM-C4"],
        payment_method="RAZORPAY_TEST",
        payment_ref="pay_sim_seed01",
        payment_id=pay1["payment_id"],
        razorpay_order_id="order_sim_seed01",
        razorpay_payment_id="pay_sim_seed01",
        payment_status="paid",
    )
    repo.update_payment(pay1["payment_id"], {"ticket_id": t1["ticket_id"]})

    pay2 = repo.create_payment(
        {
            "payment_id": "pay_seed_02",
            "order_id": "ORD-SEED0002",
            "razorpay_order_id": "order_sim_seed02",
            "razorpay_payment_id": "pay_sim_seed02",
            "user_id": attendee["user_id"],
            "user_name": attendee["name"],
            "user_email": attendee["email"],
            "event_id": "evt_hoops_classic",
            "event_title": "All-Star Courtside Invitational",
            "tier": "VIP",
            "quantity": 1,
            "seats": ["VIP-A5"],
            "amount_inr": 5999.0,
            "currency": "INR",
            "method": "QR_UPI",
            "status": "captured",
        }
    )
    t2 = repo.book_tickets(
        user_id=attendee["user_id"],
        user_name=attendee["name"],
        user_email=attendee["email"],
        event_id="evt_hoops_classic",
        tier_name="VIP",
        quantity=1,
        seats=["VIP-A5"],
        payment_method="QR_UPI",
        payment_ref="UPI-SEED-99201",
        payment_id=pay2["payment_id"],
        razorpay_order_id="order_sim_seed02",
        razorpay_payment_id="pay_sim_seed02",
        payment_status="paid",
    )
    repo.update_payment(pay2["payment_id"], {"ticket_id": t2["ticket_id"]})

    if pdf_dir:
        from sportsphere.services.ticket_service import generate_ticket_pdf

        generate_ticket_pdf(t1, pdf_dir)
        generate_ticket_pdf(t2, pdf_dir)

    sns.publish(
        subject="SportSphere Platform Initialized",
        message="Cloud infrastructure online: DynamoDB schema, Razorpay gateway, ReportLab PDF, and SNS pipeline active.",
        event_type="SYSTEM_BOOTSTRAP",
        actor=admin["email"],
        metadata={"seeded_events": len(sample_events), "sample_tickets": [t1["ticket_code"], t2["ticket_code"]]},
        target_user_id="ALL",
    )
    sns.publish(
        subject=f"Ticket Confirmed: {t1['event_title']}",
        message=f"{attendee['name']} booked {t1['quantity']}x {t1['tier']} pass ({t1['ticket_code']}).",
        event_type="TICKET_BOOKED",
        actor=attendee["email"],
        metadata={"ticket_id": t1["ticket_id"], "event_id": t1["event_id"], "total": t1["total_price"]},
        target_user_id=attendee["user_id"],
    )
    if email_svc is not None:
        email_svc.send_ticket_email(t1)
        email_svc.send_ticket_email(t2)
