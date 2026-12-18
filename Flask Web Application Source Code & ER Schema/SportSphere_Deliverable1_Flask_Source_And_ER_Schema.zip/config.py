import os
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


class Config:
    """Base configuration for SportSphere supporting both AWS EC2 and local mode."""

    APP_NAME = "SportSphere"
    APP_TAGLINE = "Book. Play. Enjoy."
    CONTACT_EMAIL = os.environ.get("CONTACT_EMAIL", "bmdgouse123@gmail.com")
    CONTACT_PHONE = os.environ.get("CONTACT_PHONE", "9948868301")
    CONTACT_INSTAGRAM = os.environ.get("CONTACT_INSTAGRAM", "gouse.exe")
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-sportsphere-change-in-production-key")
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true"
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024  # 5 MB upload limit

    # Storage mode: 'auto' (uses DynamoDB if AWS_REGION + USE_AWS=true or DYNAMODB_ENDPOINT_URL is set, else local JSON),
    # 'dynamodb', or 'local'
    STORAGE_BACKEND = os.environ.get("STORAGE_BACKEND", "auto").lower()
    LOCAL_DB_PATH = os.environ.get(
        "LOCAL_DB_PATH",
        os.path.join(BASE_DIR, "instance", "sportsphere_db.json"),
    )
    GENERATED_TICKETS_DIR = os.environ.get(
        "GENERATED_TICKETS_DIR",
        os.path.join(BASE_DIR, "generated_tickets"),
    )
    UPLOAD_FOLDER = os.path.join(BASE_DIR, "sportsphere", "static", "images", "uploads")
    ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}

    # AWS Configuration (EC2 IAM Role or env credentials)
    AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")
    USE_AWS = os.environ.get("USE_AWS", "false").lower() == "true"
    DYNAMODB_ENDPOINT_URL = os.environ.get("DYNAMODB_ENDPOINT_URL") or None

    # DynamoDB Table Names
    DYNAMODB_USERS_TABLE = os.environ.get("DYNAMODB_USERS_TABLE", "SportSphere_Users")
    DYNAMODB_EVENTS_TABLE = os.environ.get("DYNAMODB_EVENTS_TABLE", "SportSphere_Events")
    DYNAMODB_TICKETS_TABLE = os.environ.get("DYNAMODB_TICKETS_TABLE", "SportSphere_Tickets")
    DYNAMODB_PAYMENTS_TABLE = os.environ.get("DYNAMODB_PAYMENTS_TABLE", "SportSphere_Payments")
    DYNAMODB_NOTIFICATIONS_TABLE = os.environ.get("DYNAMODB_NOTIFICATIONS_TABLE", "SportSphere_Notifications")
    DYNAMODB_AUDIT_TABLE = os.environ.get("DYNAMODB_AUDIT_TABLE", "SportSphere_AuditLogs")

    # Amazon SNS Configuration
    SNS_TOPIC_ARN = os.environ.get("SNS_TOPIC_ARN") or None
    SNS_ENDPOINT_URL = os.environ.get("SNS_ENDPOINT_URL") or None

    # Amazon SES Configuration
    USE_SES = os.environ.get("USE_SES", "false").lower() == "true"
    SES_SENDER_EMAIL = os.environ.get("SES_SENDER_EMAIL") or None
    SES_REGION = os.environ.get("SES_REGION") or AWS_REGION

    # Gmail SMTP Fallback Configuration
    GMAIL_USER = os.environ.get("GMAIL_USER") or None
    GMAIL_APP_PASSWORD = os.environ.get("GMAIL_APP_PASSWORD") or None
    GMAIL_SENDER_NAME = os.environ.get("GMAIL_SENDER_NAME", "SportSphere Tickets")

    # Razorpay Payment Gateway Configuration
    RAZORPAY_KEY_ID = os.environ.get("RAZORPAY_KEY_ID") or None
    RAZORPAY_KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET") or None
    RAZORPAY_WEBHOOK_SECRET = os.environ.get("RAZORPAY_WEBHOOK_SECRET") or None

    # Payment QR Configuration (UPI ID + optional custom QR image in static/images/payment_qr.png)
    PAYMENT_UPI_ID = os.environ.get("PAYMENT_UPI_ID", "sportsphere@upi")
    PAYMENT_PAYEE_NAME = os.environ.get("PAYMENT_PAYEE_NAME", "SportSphere Events")

    # Rate Limiting
    RATELIMIT_ENABLED = os.environ.get("RATELIMIT_ENABLED", "true").lower() == "true"
    RATELIMIT_DEFAULT = os.environ.get("RATELIMIT_DEFAULT", "200 per hour")

    # Seed demo accounts & events on startup if database is empty
    SEED_DEMO_DATA = os.environ.get("SEED_DEMO_DATA", "true").lower() == "true"
    TESTING = False


class TestConfig(Config):
    """Configuration for automated test suite."""

    TESTING = True
    STORAGE_BACKEND = "local"
    SEED_DEMO_DATA = False
    RATELIMIT_ENABLED = False
