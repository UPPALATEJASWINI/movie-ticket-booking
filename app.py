"""
Movie Magic: Smart Movie Ticket Booking System
==============================================
Backend application built with Python Flask and AWS SDK (Boto3).

Supported AWS Services:
1. Amazon DynamoDB  - Stores users, movies, showtimes/seat maps, and bookings.
2. Amazon SNS       - Sends booking confirmation & cancellation notifications.
3. AWS IAM          - Authenticates via EC2 IAM Role or IAM User credentials.
4. Amazon EC2       - Production-ready Flask/Gunicorn server configuration.
"""

import os
import uuid
import logging
from datetime import datetime, timezone
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError
from flask import (
    Flask,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

# ---------------------------------------------------------------------------
# Logging & Flask App Initialization
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("movie_magic")

app = Flask(__name__, template_folder="templates")
app.secret_key = os.environ.get(
    "FLASK_SECRET_KEY", "movie-magic-secret-key-change-in-production"
)

# ---------------------------------------------------------------------------
# AWS Configuration (Reads from Environment Variables or EC2 IAM Role)
# ---------------------------------------------------------------------------
AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")
SNS_TOPIC_ARN = os.environ.get("SNS_TOPIC_ARN", "")

# DynamoDB Table Names
USERS_TABLE_NAME = os.environ.get("DYNAMODB_USERS_TABLE", "MovieMagic_Users")
MOVIES_TABLE_NAME = os.environ.get("DYNAMODB_MOVIES_TABLE", "MovieMagic_Movies")
SHOWTIMES_TABLE_NAME = os.environ.get("DYNAMODB_SHOWTIMES_TABLE", "MovieMagic_Showtimes")
BOOKINGS_TABLE_NAME = os.environ.get("DYNAMODB_BOOKINGS_TABLE", "MovieMagic_Bookings")

# Seat Layout Configuration (Rows A-H, 12 seats per row = 96 seats/screen)
SEAT_ROWS = ["A", "B", "C", "D", "E", "F", "G", "H"]
SEATS_PER_ROW = 12
CONVENIENCE_FEE_PER_TICKET = 25


# ---------------------------------------------------------------------------
# Helper Utilities
# ---------------------------------------------------------------------------
def decimal_to_native(obj):
    """Recursively convert DynamoDB Decimal values into int/float for Jinja & JSON."""
    if isinstance(obj, list):
        return [decimal_to_native(item) for item in obj]
    if isinstance(obj, dict):
        return {k: decimal_to_native(v) for k, v in obj.items()}
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    return obj


def to_dynamodb_number(value):
    """Convert numeric values safely to Decimal for DynamoDB."""
    return Decimal(str(value))


def get_seat_tier(seat_code: str) -> str:
    """Return tier name ('classic', 'premium', or 'vip') for a seat code like 'C5'."""
    row = seat_code[0].upper()
    if row in ("A", "B"):
        return "classic"
    if row in ("C", "D", "E", "F"):
        return "premium"
    return "vip"


def get_seat_price(showtime: dict, seat_code: str) -> int:
    """Calculate the ticket price of a single seat based on its row tier."""
    tier = get_seat_tier(seat_code)
    if tier == "classic":
        return int(showtime.get("price_classic", 180))
    if tier == "premium":
        return int(showtime.get("price_premium", 260))
    return int(showtime.get("price_vip", 420))


# ---------------------------------------------------------------------------
# Sample Seed Data (Used for initial AWS DynamoDB seeding & Local Demo Mode)
# ---------------------------------------------------------------------------
def build_sample_data():
    """Return sample movies and showtimes for quick setup."""
    movies = [
        {
            "movie_id": "mov-001",
            "title": "Stellar Horizon",
            "genre": "Sci-Fi",
            "language": "English",
            "duration_mins": 148,
            "rating": "9.1",
            "certificate": "UA",
            "release_date": "2026-12-11",
            "director": "Elena Vance",
            "cast": ["Liam Mercer", "Aria Thorne", "Kenji Sato"],
            "description": (
                "When a deep-space relay detects a rhythmic signal from beyond the Kuiper Belt, "
                "a rogue astrophysicist and an orbital salvage crew race against solar storms "
                "to unlock humanity's first interstellar message."
            ),
            "poster_color": "#0f2027,#203a43,#2c5364",
            "accent_color": "#38bdf8",
            "poster_url": "",
            "status": "now_showing",
            "base_price": 220,
        },
        {
            "movie_id": "mov-002",
            "title": "Crimson Monsoon",
            "genre": "Thriller",
            "language": "Hindi",
            "duration_mins": 136,
            "rating": "8.8",
            "certificate": "UA",
            "release_date": "2026-12-04",
            "director": "Raghav Menon",
            "cast": ["Vikramaditya Rao", "Meera Kapoor", "Kabir Sen"],
            "description": (
                "During Mumbai's heaviest storm in a century, a forensic sound analyst uncovers "
                "a coded broadcast hidden inside emergency radio traffic, pulling her into a "
                "high-stakes citywide conspiracy."
            ),
            "poster_color": "#2b0a14,#6b0f26,#9e1b32",
            "accent_color": "#fb7185",
            "poster_url": "",
            "status": "now_showing",
            "base_price": 200,
        },
        {
            "movie_id": "mov-003",
            "title": "The Clockmaker's Waltz",
            "genre": "Drama",
            "language": "English",
            "duration_mins": 124,
            "rating": "8.6",
            "certificate": "U",
            "release_date": "2026-11-28",
            "director": "Clara Lindqvist",
            "cast": ["Arthur Finch", "Nora Bell", "Julian Brooks"],
            "description": (
                "In an alpine town where timepieces govern daily life, an aging master horologist "
                "and a young jazz pianist form an unlikely bond while restoring a century-old "
                "musical automaton."
            ),
            "poster_color": "#241909,#543a14,#8c6222",
            "accent_color": "#fbbf24",
            "poster_url": "",
            "status": "now_showing",
            "base_price": 180,
        },
        {
            "movie_id": "mov-004",
            "title": "Neon Samurai: Zero",
            "genre": "Action",
            "language": "Japanese",
            "duration_mins": 132,
            "rating": "9.0",
            "certificate": "A",
            "release_date": "2026-12-14",
            "director": "Takeshi Mori",
            "cast": ["Ren Takahashi", "Yuki Tanaka", "Kaito Abe"],
            "description": (
                "In 2094 Neo-Osaka, an ex-cybernetic courier must escort a sentient memory core "
                "across three fortified districts before midnight."
            ),
            "poster_color": "#140b2e,#3b1578,#6d28d9",
            "accent_color": "#c084fc",
            "poster_url": "",
            "status": "now_showing",
            "base_price": 240,
        },
        {
            "movie_id": "mov-005",
            "title": "Emerald Canopy",
            "genre": "Adventure",
            "language": "Tamil",
            "duration_mins": 142,
            "rating": "8.5",
            "certificate": "U",
            "release_date": "2026-12-18",
            "director": "Arjun Sundar",
            "cast": ["Karthik Varma", "Divya Krishnan", "Prakash Iyer"],
            "description": (
                "Two wildlife cartographers venture deep into the Western Ghats to map an "
                "uncharted valley, discovering ancient stone sanctuaries and a race to protect them."
            ),
            "poster_color": "#052e16,#14532d,#15803d",
            "accent_color": "#4ade80",
            "poster_url": "",
            "status": "now_showing",
            "base_price": 190,
        },
        {
            "movie_id": "mov-006",
            "title": "Echoes of Solstice",
            "genre": "Mystery",
            "language": "English",
            "duration_mins": 129,
            "rating": "8.7",
            "certificate": "UA",
            "release_date": "2027-01-08",
            "director": "Maya Sterling",
            "cast": ["Sienna Blake", "Devon Cole", "Iris Wu"],
            "description": (
                "An Arctic research station goes silent on the longest night of the year, leaving "
                "behind only seven synchronized audio diaries."
            ),
            "poster_color": "#082f49,#0c4a6e,#0369a1",
            "accent_color": "#67e8f9",
            "poster_url": "",
            "status": "coming_soon",
            "base_price": 210,
        },
    ]

    showtimes = [
        {
            "showtime_id": "show-001",
            "movie_id": "mov-001",
            "theater_name": "CineMagic IMAX Arena",
            "location": "Downtown Central Mall",
            "screen_name": "IMAX Screen 1",
            "show_date": "2026-12-19",
            "show_time": "10:30 AM",
            "format": "IMAX 3D",
            "price_classic": 220,
            "price_premium": 320,
            "price_vip": 520,
            "booked_seats": ["D5", "D6", "D7", "E5", "E6", "G4", "G5"],
            "version": 1,
        },
        {
            "showtime_id": "show-002",
            "movie_id": "mov-001",
            "theater_name": "CineMagic IMAX Arena",
            "location": "Downtown Central Mall",
            "screen_name": "IMAX Screen 1",
            "show_date": "2026-12-19",
            "show_time": "06:45 PM",
            "format": "IMAX 3D",
            "price_classic": 250,
            "price_premium": 360,
            "price_vip": 580,
            "booked_seats": ["C4", "C5", "D4", "D5", "D6", "D7", "E6", "E7", "H6", "H7"],
            "version": 1,
        },
        {
            "showtime_id": "show-003",
            "movie_id": "mov-001",
            "theater_name": "Starlight Luxe Multiplex",
            "location": "Riverside Boulevard",
            "screen_name": "Dolby Atmos 2",
            "show_date": "2026-12-20",
            "show_time": "09:15 PM",
            "format": "Dolby Atmos",
            "price_classic": 200,
            "price_premium": 290,
            "price_vip": 460,
            "booked_seats": ["A3", "A4", "E4", "E5"],
            "version": 1,
        },
        {
            "showtime_id": "show-004",
            "movie_id": "mov-002",
            "theater_name": "Starlight Luxe Multiplex",
            "location": "Riverside Boulevard",
            "screen_name": "Screen 3",
            "show_date": "2026-12-19",
            "show_time": "04:15 PM",
            "format": "Dolby Atmos",
            "price_classic": 180,
            "price_premium": 260,
            "price_vip": 420,
            "booked_seats": ["C6", "C7", "D6", "D7", "F5", "F6"],
            "version": 1,
        },
        {
            "showtime_id": "show-005",
            "movie_id": "mov-002",
            "theater_name": "Grand Meridian Cinemas",
            "location": "Tech Park Plaza",
            "screen_name": "Audi 1",
            "show_date": "2026-12-19",
            "show_time": "08:00 PM",
            "format": "2D",
            "price_classic": 170,
            "price_premium": 240,
            "price_vip": 390,
            "booked_seats": ["D3", "D4", "E8", "E9"],
            "version": 1,
        },
        {
            "showtime_id": "show-006",
            "movie_id": "mov-003",
            "theater_name": "Heritage Art House",
            "location": "Old Town Square",
            "screen_name": "Velvet Hall",
            "show_date": "2026-12-19",
            "show_time": "05:30 PM",
            "format": "2D",
            "price_classic": 160,
            "price_premium": 230,
            "price_vip": 380,
            "booked_seats": ["D5", "D6", "G6", "G7"],
            "version": 1,
        },
        {
            "showtime_id": "show-007",
            "movie_id": "mov-004",
            "theater_name": "CineMagic IMAX Arena",
            "location": "Downtown Central Mall",
            "screen_name": "4DX Screen 4",
            "show_date": "2026-12-19",
            "show_time": "09:45 PM",
            "format": "4DX",
            "price_classic": 240,
            "price_premium": 340,
            "price_vip": 540,
            "booked_seats": ["C5", "C6", "D5", "D6", "D7", "E5", "E6", "G5", "G6"],
            "version": 1,
        },
        {
            "showtime_id": "show-008",
            "movie_id": "mov-005",
            "theater_name": "Grand Meridian Cinemas",
            "location": "Tech Park Plaza",
            "screen_name": "Dolby Screen 2",
            "show_date": "2026-12-20",
            "show_time": "01:30 PM",
            "format": "Dolby Atmos",
            "price_classic": 180,
            "price_premium": 250,
            "price_vip": 410,
            "booked_seats": ["B5", "B6", "E6", "E7"],
            "version": 1,
        },
    ]

    return movies, showtimes


# ---------------------------------------------------------------------------
# AWS Service Layer (Boto3 DynamoDB + Amazon SNS) with Graceful Local Fallback
# ---------------------------------------------------------------------------
class MovieMagicStore:
    """
    Data & Notification abstraction layer.
    Uses Amazon DynamoDB and Amazon SNS via Boto3 when AWS credentials & tables
    are available. Automatically falls back to an in-memory store for local
    beginner testing if AWS is not configured yet (unless FORCE_AWS=true).
    """

    def __init__(self):
        self.aws_connected = False
        self.sns_connected = False
        self.mode_reason = "Not initialized"
        self.dynamodb = None
        self.sns_client = None
        self.users_table = None
        self.movies_table = None
        self.showtimes_table = None
        self.bookings_table = None

        # Local in-memory fallback store (used only when AWS is unavailable)
        movies, showtimes = build_sample_data()
        self.local_users = {
            "admin@moviemagic.com": {
                "user_id": "usr-admin",
                "email": "admin@moviemagic.com",
                "name": "Movie Magic Admin",
                "phone": "+15550100000",
                "password_hash": generate_password_hash("admin123"),
                "role": "admin",
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
            "demo@moviemagic.com": {
                "user_id": "usr-demo",
                "email": "demo@moviemagic.com",
                "name": "Alex Rivera",
                "phone": "+15550101234",
                "password_hash": generate_password_hash("demo123"),
                "role": "user",
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
        }
        self.local_movies = {m["movie_id"]: m for m in movies}
        self.local_showtimes = {s["showtime_id"]: s for s in showtimes}
        self.local_bookings = {}

        self._connect_aws()

    def _connect_aws(self):
        """Initialize Boto3 clients for DynamoDB and SNS."""
        force_aws = os.environ.get("FORCE_AWS", "false").lower() == "true"
        demo_mode = os.environ.get("DEMO_MODE", "auto").lower()

        if demo_mode == "true":
            self.mode_reason = "DEMO_MODE=true set in environment"
            logger.info("Running in Local Demo Mode (%s)", self.mode_reason)
            return

        try:
            session_kwargs = {"region_name": AWS_REGION}
            self.dynamodb = boto3.resource("dynamodb", **session_kwargs)
            self.users_table = self.dynamodb.Table(USERS_TABLE_NAME)
            self.movies_table = self.dynamodb.Table(MOVIES_TABLE_NAME)
            self.showtimes_table = self.dynamodb.Table(SHOWTIMES_TABLE_NAME)
            self.bookings_table = self.dynamodb.Table(BOOKINGS_TABLE_NAME)

            # Verify DynamoDB connectivity & table existence
            self.movies_table.load()
            self.showtimes_table.load()
            self.bookings_table.load()
            self.users_table.load()
            self.aws_connected = True
            self.mode_reason = f"Connected to Amazon DynamoDB ({AWS_REGION})"
            logger.info(self.mode_reason)

            # Initialize Amazon SNS client if Topic ARN is provided
            self.sns_client = boto3.client("sns", **session_kwargs)
            if SNS_TOPIC_ARN:
                self.sns_connected = True
                logger.info("Amazon SNS enabled with topic: %s", SNS_TOPIC_ARN)
            else:
                logger.info("SNS_TOPIC_ARN not set; SNS notifications logged locally.")

        except (NoCredentialsError, ClientError, BotoCoreError) as exc:
            if force_aws:
                logger.error("FORCE_AWS=true but AWS connection failed: %s", exc)
                raise
            self.aws_connected = False
            self.sns_connected = False
            self.mode_reason = (
                f"Local Demo Mode (AWS fallback: {type(exc).__name__})"
            )
            logger.warning(
                "AWS DynamoDB unavailable (%s). Falling back to Local Demo Mode.",
                exc,
            )

    # --- Users Operations ---
    def get_user(self, email: str):
        email = email.strip().lower()
        if self.aws_connected:
            resp = self.users_table.get_item(Key={"email": email})
            item = resp.get("Item")
            return decimal_to_native(item) if item else None
        return self.local_users.get(email)

    def create_user(self, name: str, email: str, phone: str, password: str, role: str = "user"):
        email = email.strip().lower()
        user_item = {
            "user_id": f"usr-{uuid.uuid4().hex[:8]}",
            "email": email,
            "name": name.strip(),
            "phone": phone.strip(),
            "password_hash": generate_password_hash(password),
            "role": role,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        if self.aws_connected:
            self.users_table.put_item(
                Item=user_item,
                ConditionExpression="attribute_not_exists(email)",
            )
        else:
            if email in self.local_users:
                raise ValueError("User already exists")
            self.local_users[email] = user_item
        return user_item

    # --- Movies Operations ---
    def list_movies(self):
        if self.aws_connected:
            resp = self.movies_table.scan()
            items = decimal_to_native(resp.get("Items", []))
            while "LastEvaluatedKey" in resp:
                resp = self.movies_table.scan(ExclusiveStartKey=resp["LastEvaluatedKey"])
                items.extend(decimal_to_native(resp.get("Items", [])))
            return sorted(items, key=lambda m: m.get("release_date", ""), reverse=True)
        return sorted(
            self.local_movies.values(),
            key=lambda m: m.get("release_date", ""),
            reverse=True,
        )

    def get_movie(self, movie_id: str):
        if self.aws_connected:
            resp = self.movies_table.get_item(Key={"movie_id": movie_id})
            item = resp.get("Item")
            return decimal_to_native(item) if item else None
        return self.local_movies.get(movie_id)

    def save_movie(self, movie: dict):
        if self.aws_connected:
            ddb_item = dict(movie)
            ddb_item["duration_mins"] = to_dynamodb_number(movie["duration_mins"])
            ddb_item["base_price"] = to_dynamodb_number(movie["base_price"])
            self.movies_table.put_item(Item=ddb_item)
        else:
            self.local_movies[movie["movie_id"]] = movie
        return movie

    # --- Showtimes Operations ---
    def list_showtimes(self, movie_id: str = None):
        if self.aws_connected:
            if movie_id:
                resp = self.showtimes_table.scan(
                    FilterExpression=Attr("movie_id").eq(movie_id)
                )
            else:
                resp = self.showtimes_table.scan()
            items = decimal_to_native(resp.get("Items", []))
            return sorted(
                items,
                key=lambda s: (s.get("show_date", ""), s.get("show_time", "")),
            )
        items = list(self.local_showtimes.values())
        if movie_id:
            items = [s for s in items if s.get("movie_id") == movie_id]
        return sorted(
            items,
            key=lambda s: (s.get("show_date", ""), s.get("show_time", "")),
        )

    def get_showtime(self, showtime_id: str):
        if self.aws_connected:
            resp = self.showtimes_table.get_item(Key={"showtime_id": showtime_id})
            item = resp.get("Item")
            return decimal_to_native(item) if item else None
        return self.local_showtimes.get(showtime_id)

    def save_showtime(self, showtime: dict):
        if self.aws_connected:
            ddb_item = dict(showtime)
            ddb_item["price_classic"] = to_dynamodb_number(showtime["price_classic"])
            ddb_item["price_premium"] = to_dynamodb_number(showtime["price_premium"])
            ddb_item["price_vip"] = to_dynamodb_number(showtime["price_vip"])
            ddb_item["version"] = to_dynamodb_number(showtime.get("version", 1))
            self.showtimes_table.put_item(Item=ddb_item)
        else:
            self.local_showtimes[showtime["showtime_id"]] = showtime
        return showtime

    # --- Booking & Atomic Seat Reservation ---
    def create_booking(
        self,
        showtime_id: str,
        seats: list,
        user_name: str,
        user_email: str,
        user_phone: str,
    ):
        """
        Validate seat availability, reserve seats atomically (using DynamoDB
        optimistic locking via `version`), save booking record, and publish
        an Amazon SNS notification.
        """
        showtime = self.get_showtime(showtime_id)
        if not showtime:
            raise ValueError("Selected showtime was not found.")

        movie = self.get_movie(showtime["movie_id"])
        if not movie:
            raise ValueError("Associated movie was not found.")

        normalized_seats = sorted({s.strip().upper() for s in seats if s.strip()})
        if not normalized_seats:
            raise ValueError("Please select at least one seat.")

        valid_seats = {f"{r}{c}" for r in SEAT_ROWS for c in range(1, SEATS_PER_ROW + 1)}
        invalid = [s for s in normalized_seats if s not in valid_seats]
        if invalid:
            raise ValueError(f"Invalid seat selection: {', '.join(invalid)}")

        already_booked = set(showtime.get("booked_seats", []))
        conflicts = [s for s in normalized_seats if s in already_booked]
        if conflicts:
            raise ValueError(
                f"Seats {', '.join(conflicts)} were just booked by someone else. Please pick different seats."
            )

        updated_booked = sorted(already_booked.union(normalized_seats))
        current_version = int(showtime.get("version", 1))

        ticket_subtotal = sum(get_seat_price(showtime, s) for s in normalized_seats)
        convenience_fee = len(normalized_seats) * CONVENIENCE_FEE_PER_TICKET
        total_amount = ticket_subtotal + convenience_fee

        booking_id = f"MM-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
        created_at = datetime.now(timezone.utc).isoformat()

        booking_item = {
            "booking_id": booking_id,
            "user_email": user_email.strip().lower(),
            "user_name": user_name.strip(),
            "user_phone": user_phone.strip(),
            "movie_id": movie["movie_id"],
            "movie_title": movie["title"],
            "showtime_id": showtime_id,
            "theater_name": showtime["theater_name"],
            "location": showtime.get("location", ""),
            "screen_name": showtime.get("screen_name", ""),
            "format": showtime.get("format", "2D"),
            "show_date": showtime["show_date"],
            "show_time": showtime["show_time"],
            "seats": normalized_seats,
            "seat_count": len(normalized_seats),
            "ticket_subtotal": ticket_subtotal,
            "convenience_fee": convenience_fee,
            "total_amount": total_amount,
            "payment_status": "CONFIRMED",
            "sns_notified": False,
            "created_at": created_at,
        }

        if self.aws_connected:
            # Optimistic concurrency update on MovieMagic_Showtimes
            try:
                self.showtimes_table.update_item(
                    Key={"showtime_id": showtime_id},
                    UpdateExpression="SET booked_seats = :bs, version = :new_v",
                    ConditionExpression="version = :cur_v",
                    ExpressionAttributeValues={
                        ":bs": updated_booked,
                        ":new_v": to_dynamodb_number(current_version + 1),
                        ":cur_v": to_dynamodb_number(current_version),
                    },
                )
            except ClientError as exc:
                if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                    raise ValueError(
                        "Seat map changed while confirming. Please refresh and try again."
                    )
                raise

            ddb_booking = dict(booking_item)
            for num_field in (
                "seat_count",
                "ticket_subtotal",
                "convenience_fee",
                "total_amount",
            ):
                ddb_booking[num_field] = to_dynamodb_number(booking_item[num_field])

            self.bookings_table.put_item(Item=ddb_booking)
        else:
            showtime["booked_seats"] = updated_booked
            showtime["version"] = current_version + 1
            self.local_bookings[booking_id] = booking_item

        # Publish booking confirmation via Amazon SNS
        sns_sent = self.send_sns_notification(
            subject=f"Movie Magic Ticket Confirmed: {movie['title']} ({booking_id})",
            message=(
                f"Hello {booking_item['user_name']},\n\n"
                f"Your Movie Magic booking is CONFIRMED!\n"
                f"----------------------------------------\n"
                f"Booking ID : {booking_id}\n"
                f"Movie      : {movie['title']} ({showtime.get('format', '2D')})\n"
                f"Theater    : {showtime['theater_name']} - {showtime.get('screen_name', '')}\n"
                f"Date & Time: {showtime['show_date']} at {showtime['show_time']}\n"
                f"Seats      : {', '.join(normalized_seats)}\n"
                f"Total Paid : INR {total_amount}\n"
                f"----------------------------------------\n"
                f"Show your Booking ID at the cinema entrance. Enjoy the show!"
            ),
        )
        booking_item["sns_notified"] = sns_sent

        if self.aws_connected and sns_sent:
            self.bookings_table.update_item(
                Key={"booking_id": booking_id},
                UpdateExpression="SET sns_notified = :val",
                ExpressionAttributeValues={":val": True},
            )
        elif not self.aws_connected:
            self.local_bookings[booking_id]["sns_notified"] = sns_sent

        return booking_item

    def get_booking(self, booking_id: str):
        if self.aws_connected:
            resp = self.bookings_table.get_item(Key={"booking_id": booking_id})
            item = resp.get("Item")
            return decimal_to_native(item) if item else None
        return self.local_bookings.get(booking_id)

    def list_bookings(self, email: str = None):
        if self.aws_connected:
            if email:
                resp = self.bookings_table.scan(
                    FilterExpression=Attr("user_email").eq(email.strip().lower())
                )
            else:
                resp = self.bookings_table.scan()
            items = decimal_to_native(resp.get("Items", []))
            return sorted(items, key=lambda b: b.get("created_at", ""), reverse=True)

        items = list(self.local_bookings.values())
        if email:
            target = email.strip().lower()
            items = [b for b in items if b.get("user_email") == target]
        return sorted(items, key=lambda b: b.get("created_at", ""), reverse=True)

    def cancel_booking(self, booking_id: str):
        booking = self.get_booking(booking_id)
        if not booking:
            raise ValueError("Booking not found.")
        if booking.get("payment_status") == "CANCELLED":
            raise ValueError("Booking is already cancelled.")

        showtime = self.get_showtime(booking["showtime_id"])
        if showtime:
            seats_to_release = set(booking.get("seats", []))
            remaining_seats = sorted(
                [s for s in showtime.get("booked_seats", []) if s not in seats_to_release]
            )
            new_version = int(showtime.get("version", 1)) + 1
            if self.aws_connected:
                self.showtimes_table.update_item(
                    Key={"showtime_id": showtime["showtime_id"]},
                    UpdateExpression="SET booked_seats = :bs, version = :v",
                    ExpressionAttributeValues={
                        ":bs": remaining_seats,
                        ":v": to_dynamodb_number(new_version),
                    },
                )
            else:
                showtime["booked_seats"] = remaining_seats
                showtime["version"] = new_version

        if self.aws_connected:
            self.bookings_table.update_item(
                Key={"booking_id": booking_id},
                UpdateExpression="SET payment_status = :st",
                ExpressionAttributeValues={":st": "CANCELLED"},
            )
        else:
            booking["payment_status"] = "CANCELLED"

        self.send_sns_notification(
            subject=f"Movie Magic Booking Cancelled: {booking_id}",
            message=(
                f"Hello {booking['user_name']},\n\n"
                f"Your booking {booking_id} for {booking['movie_title']} "
                f"({booking['show_date']} at {booking['show_time']}) has been CANCELLED.\n"
                f"Released Seats: {', '.join(booking.get('seats', []))}\n"
                f"Refund of INR {booking['total_amount']} will be processed shortly."
            ),
        )
        booking["payment_status"] = "CANCELLED"
        return booking

    def seed_sample_catalog(self):
        """Insert sample movies and showtimes into active storage."""
        movies, showtimes = build_sample_data()
        for movie in movies:
            self.save_movie(movie)
        for showtime in showtimes:
            self.save_showtime(showtime)
        return len(movies), len(showtimes)

    # --- Amazon SNS Notification Helper ---
    def send_sns_notification(self, subject: str, message: str) -> bool:
        """Publish an alert to Amazon SNS topic if configured."""
        if self.sns_connected and self.sns_client and SNS_TOPIC_ARN:
            try:
                self.sns_client.publish(
                    TopicArn=SNS_TOPIC_ARN,
                    Subject=subject[:100],
                    Message=message,
                )
                logger.info("Amazon SNS notification sent: %s", subject)
                return True
            except (ClientError, BotoCoreError) as exc:
                logger.error("Failed to publish to Amazon SNS: %s", exc)
                return False
        logger.info("[SNS Preview - Topic not configured] %s | %s", subject, message.replace("\n", " "))
        return False


store = MovieMagicStore()


# ---------------------------------------------------------------------------
# Template Context Processor
# ---------------------------------------------------------------------------
@app.context_processor
def inject_global_context():
    return {
        "current_user": session.get("user"),
        "aws_connected": store.aws_connected,
        "sns_connected": store.sns_connected,
        "storage_mode": store.mode_reason,
    }


# ---------------------------------------------------------------------------
# Web Application Routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    """Home page with smart search, genre/language filtering, and movie grid."""
    query = request.args.get("q", "").strip().lower()
    selected_genre = request.args.get("genre", "All").strip()
    selected_language = request.args.get("language", "All").strip()
    selected_status = request.args.get("status", "all").strip()

    all_movies = store.list_movies()
    genres = sorted({m.get("genre", "Drama") for m in all_movies})
    languages = sorted({m.get("language", "English") for m in all_movies})

    filtered = []
    for m in all_movies:
        if query and query not in m.get("title", "").lower() and query not in m.get("genre", "").lower():
            continue
        if selected_genre != "All" and m.get("genre") != selected_genre:
            continue
        if selected_language != "All" and m.get("language") != selected_language:
            continue
        if selected_status != "all" and m.get("status") != selected_status:
            continue
        filtered.append(m)

    featured_movie = next(
        (m for m in all_movies if m.get("status") == "now_showing"),
        all_movies[0] if all_movies else None,
    )

    return render_template(
        "index.html",
        movies=filtered,
        featured_movie=featured_movie,
        genres=genres,
        languages=languages,
        selected_genre=selected_genre,
        selected_language=selected_language,
        selected_status=selected_status,
        search_query=request.args.get("q", ""),
    )


@app.route("/movie/<movie_id>")
def movie_details(movie_id):
    """Movie overview, cast, pricing tiers, and available showtimes."""
    movie = store.get_movie(movie_id)
    if not movie:
        flash("Movie not found.", "error")
        return redirect(url_for("index"))

    showtimes = store.list_showtimes(movie_id=movie_id)
    for s in showtimes:
        booked_count = len(s.get("booked_seats", []))
        total_seats = len(SEAT_ROWS) * SEATS_PER_ROW
        s["available_seats"] = max(0, total_seats - booked_count)
        s["total_seats"] = total_seats

    return render_template("movie_details.html", movie=movie, showtimes=showtimes)


@app.route("/book/<showtime_id>")
def book_seats(showtime_id):
    """Interactive cinema seat selection page."""
    showtime = store.get_showtime(showtime_id)
    if not showtime:
        flash("Showtime not found.", "error")
        return redirect(url_for("index"))

    movie = store.get_movie(showtime["movie_id"])
    if not movie:
        flash("Movie not found.", "error")
        return redirect(url_for("index"))

    booked_seats = set(showtime.get("booked_seats", []))
    seat_grid = []
    for row in SEAT_ROWS:
        row_seats = []
        for col in range(1, SEATS_PER_ROW + 1):
            code = f"{row}{col}"
            row_seats.append(
                {
                    "code": code,
                    "col": col,
                    "tier": get_seat_tier(code),
                    "price": get_seat_price(showtime, code),
                    "is_booked": code in booked_seats,
                }
            )
        seat_grid.append(
            {
                "row": row,
                "tier": get_seat_tier(f"{row}1"),
                "price": get_seat_price(showtime, f"{row}1"),
                "seats": row_seats,
            }
        )

    return render_template(
        "booking.html",
        movie=movie,
        showtime=showtime,
        seat_grid=seat_grid,
        convenience_fee=CONVENIENCE_FEE_PER_TICKET,
    )


@app.route("/api/book", methods=["POST"])
def api_book():
    """Create a ticket booking, update DynamoDB seats, and trigger Amazon SNS."""
    data = request.get_json(silent=True) or request.form.to_dict()
    showtime_id = data.get("showtime_id", "").strip()
    seats = data.get("seats", [])
    if isinstance(seats, str):
        seats = [s.strip() for s in seats.split(",") if s.strip()]

    user_name = data.get("user_name", "").strip()
    user_email = data.get("user_email", "").strip()
    user_phone = data.get("user_phone", "").strip()

    if not (showtime_id and user_name and user_email and seats):
        return (
            jsonify(
                {
                    "success": False,
                    "error": "Please select seats and provide your name and email address.",
                }
            ),
            400,
        )

    try:
        booking = store.create_booking(
            showtime_id=showtime_id,
            seats=seats,
            user_name=user_name,
            user_email=user_email,
            user_phone=user_phone or "Not provided",
        )
        session["last_booking_email"] = booking["user_email"]
        return jsonify(
            {
                "success": True,
                "booking_id": booking["booking_id"],
                "redirect_url": url_for("confirmation", booking_id=booking["booking_id"]),
            }
        )
    except ValueError as err:
        return jsonify({"success": False, "error": str(err)}), 409
    except Exception as exc:
        logger.exception("Unexpected booking error: %s", exc)
        return jsonify({"success": False, "error": "Unable to complete booking."}), 500


@app.route("/confirmation/<booking_id>")
def confirmation(booking_id):
    """Digital e-ticket confirmation page."""
    booking = store.get_booking(booking_id)
    if not booking:
        flash("Booking ID not found.", "error")
        return redirect(url_for("index"))
    return render_template("confirmation.html", booking=booking)


@app.route("/my-bookings")
def my_bookings():
    """Lookup and manage user bookings."""
    user = session.get("user")
    lookup_email = request.args.get("email", "").strip()
    if not lookup_email and user:
        lookup_email = user.get("email", "")
    elif not lookup_email:
        lookup_email = session.get("last_booking_email", "")

    bookings = store.list_bookings(email=lookup_email) if lookup_email else []
    return render_template(
        "my_bookings.html",
        bookings=bookings,
        lookup_email=lookup_email,
    )


@app.route("/api/cancel/<booking_id>", methods=["POST"])
def api_cancel_booking(booking_id):
    """Cancel a booking, release seats back to showtime, and notify via SNS."""
    try:
        booking = store.cancel_booking(booking_id)
        return jsonify({"success": True, "booking": booking})
    except ValueError as err:
        return jsonify({"success": False, "error": str(err)}), 400
    except Exception as exc:
        logger.exception("Error cancelling booking %s: %s", booking_id, exc)
        return jsonify({"success": False, "error": "Failed to cancel booking."}), 500


# ---------------------------------------------------------------------------
# Authentication Routes
# ---------------------------------------------------------------------------
@app.route("/login", methods=["GET", "POST"])
def login():
    """Sign in or register a new Movie Magic account."""
    if request.method == "GET":
        return render_template("login.html")

    action = request.form.get("action", "login")
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")

    if action == "register":
        name = request.form.get("name", "").strip()
        phone = request.form.get("phone", "").strip()
        if not (name and email and password):
            flash("Name, email, and password are required.", "error")
            return render_template("login.html", active_tab="register")
        try:
            user = store.create_user(name=name, email=email, phone=phone, password=password)
            session["user"] = {
                "user_id": user["user_id"],
                "name": user["name"],
                "email": user["email"],
                "phone": user.get("phone", ""),
                "role": user.get("role", "user"),
            }
            flash(f"Welcome to Movie Magic, {user['name']}!", "success")
            return redirect(url_for("index"))
        except (ValueError, ClientError):
            flash("An account with that email already exists.", "error")
            return render_template("login.html", active_tab="register")

    user = store.get_user(email)
    if not user or not check_password_hash(user["password_hash"], password):
        flash("Invalid email or password.", "error")
        return render_template("login.html", active_tab="login")

    session["user"] = {
        "user_id": user["user_id"],
        "name": user["name"],
        "email": user["email"],
        "phone": user.get("phone", ""),
        "role": user.get("role", "user"),
    }
    flash(f"Welcome back, {user['name']}!", "success")
    return redirect(url_for("index"))


@app.route("/logout")
def logout():
    """Clear active user session."""
    session.pop("user", None)
    flash("You have been signed out.", "success")
    return redirect(url_for("index"))


# ---------------------------------------------------------------------------
# Admin Dashboard Routes
# ---------------------------------------------------------------------------
@app.route("/admin")
def admin_dashboard():
    """Admin dashboard to manage movies, showtimes, DynamoDB seeding, and bookings."""
    movies = store.list_movies()
    showtimes = store.list_showtimes()
    bookings = store.list_bookings()

    confirmed_bookings = [b for b in bookings if b.get("payment_status") == "CONFIRMED"]
    total_revenue = sum(int(b.get("total_amount", 0)) for b in confirmed_bookings)
    total_tickets = sum(int(b.get("seat_count", 0)) for b in confirmed_bookings)

    return render_template(
        "admin.html",
        movies=movies,
        showtimes=showtimes,
        bookings=bookings[:20],
        stats={
            "total_movies": len(movies),
            "total_showtimes": len(showtimes),
            "total_bookings": len(confirmed_bookings),
            "total_tickets": total_tickets,
            "total_revenue": total_revenue,
        },
        table_names={
            "users": USERS_TABLE_NAME,
            "movies": MOVIES_TABLE_NAME,
            "showtimes": SHOWTIMES_TABLE_NAME,
            "bookings": BOOKINGS_TABLE_NAME,
        },
    )


@app.route("/admin/seed", methods=["POST"])
def admin_seed():
    """Seed sample movies and showtimes into DynamoDB (or local demo store)."""
    try:
        m_count, s_count = store.seed_sample_catalog()
        flash(
            f"Seeded {m_count} movies and {s_count} showtimes successfully!",
            "success",
        )
    except Exception as exc:
        logger.exception("Seeding failed: %s", exc)
        flash(f"Seeding error: {exc}", "error")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/add-movie", methods=["POST"])
def admin_add_movie():
    """Add a new movie to DynamoDB."""
    title = request.form.get("title", "").strip()
    if not title:
        flash("Movie title is required.", "error")
        return redirect(url_for("admin_dashboard"))

    movie = {
        "movie_id": f"mov-{uuid.uuid4().hex[:6]}",
        "title": title,
        "genre": request.form.get("genre", "Action").strip(),
        "language": request.form.get("language", "English").strip(),
        "duration_mins": int(request.form.get("duration_mins", 125) or 125),
        "rating": request.form.get("rating", "8.5").strip(),
        "certificate": request.form.get("certificate", "UA").strip(),
        "release_date": request.form.get("release_date", "2026-12-20").strip(),
        "director": request.form.get("director", "Movie Magic Studio").strip(),
        "cast": [
            c.strip()
            for c in request.form.get("cast", "Lead Actor, Supporting Star").split(",")
            if c.strip()
        ],
        "description": request.form.get(
            "description", "An exciting cinematic experience coming to screens."
        ).strip(),
        "poster_color": "#1e1b4b,#312e81,#4338ca",
        "accent_color": "#818cf8",
        "poster_url": request.form.get("poster_url", "").strip(),
        "status": request.form.get("status", "now_showing").strip(),
        "base_price": int(request.form.get("base_price", 200) or 200),
    }
    store.save_movie(movie)
    flash(f"Added movie '{movie['title']}' ({movie['movie_id']}).", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/add-showtime", methods=["POST"])
def admin_add_showtime():
    """Schedule a new showtime for an existing movie."""
    movie_id = request.form.get("movie_id", "").strip()
    theater_name = request.form.get("theater_name", "").strip()
    if not (movie_id and theater_name):
        flash("Movie and theater name are required.", "error")
        return redirect(url_for("admin_dashboard"))

    showtime = {
        "showtime_id": f"show-{uuid.uuid4().hex[:6]}",
        "movie_id": movie_id,
        "theater_name": theater_name,
        "location": request.form.get("location", "City Center").strip(),
        "screen_name": request.form.get("screen_name", "Screen 1").strip(),
        "show_date": request.form.get("show_date", "2026-12-21").strip(),
        "show_time": request.form.get("show_time", "07:00 PM").strip(),
        "format": request.form.get("format", "2D").strip(),
        "price_classic": int(request.form.get("price_classic", 180) or 180),
        "price_premium": int(request.form.get("price_premium", 260) or 260),
        "price_vip": int(request.form.get("price_vip", 420) or 420),
        "booked_seats": [],
        "version": 1,
    }
    store.save_showtime(showtime)
    flash(f"Scheduled showtime {showtime['showtime_id']} at {theater_name}.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/health")
def health():
    """EC2 / Load Balancer health check endpoint."""
    return jsonify(
        {
            "status": "ok",
            "service": "Movie Magic",
            "aws_dynamodb_connected": store.aws_connected,
            "aws_sns_connected": store.sns_connected,
            "mode": store.mode_reason,
            "region": AWS_REGION,
        }
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    debug_mode = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(host="0.0.0.0", port=port, debug=debug_mode)
