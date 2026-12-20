# Movie Magic: Smart Movie Ticket Booking System

A modern, full-stack smart movie ticket booking web application built with **Python Flask**, **HTML/CSS/JavaScript**, and **AWS Cloud Services** (**Amazon DynamoDB**, **Amazon SNS**, **AWS IAM**, and **Amazon EC2**) via **Boto3**.

---

## 1. Project Overview & Features

**Movie Magic** lets cinema-goers discover movies, filter by genre/language/release status, inspect theater showtimes, pick seats interactively on a responsive 3-tier theater map, and receive instant digital e-tickets + AWS SNS notifications.

### Core Features
- **Smart Movie Discovery (`/`):** Search by movie title or genre, filter by language and release status (`Now Showing` / `Coming Soon`), and view featured movie highlights.
- **Showtime & Pricing Explorer (`/movie/<movie_id>`):** Filter showtimes by date, compare theater locations, formats (`2D`, `IMAX 3D`, `Dolby Atmos`, `4DX`), and seat tier pricing (`Classic`, `Premium`, `VIP`).
- **Interactive Seat Map & Smart Seat Picker (`/book/<showtime_id>`):**
  - 96-seat cinema layout (Rows `A–H`, 12 seats per row with center aisle).
  - **Smart Seat Assistant:** Automatically finds and selects the best available adjacent seats closest to the center screen for `1–6` tickets in your chosen tier.
  - **Atomic Seat Locking:** Uses DynamoDB optimistic concurrency control (`ConditionExpression` on `version`) so two users cannot book the same seat simultaneously.
- **Digital E-Ticket Pass (`/confirmation/<booking_id>`):** Generates a printable e-ticket with a deterministic SVG pass matrix and Amazon SNS confirmation indicator.
- **Booking Management & Cancellation (`/my-bookings`):** Lookup tickets by email and cancel confirmed reservations—automatically releasing the seats back into DynamoDB and sending an SNS cancellation alert.
- **User Accounts (`/login`):** Sign in and registration backed by `MovieMagic_Users` with salted `Werkzeug` password hashing.
- **Admin & AWS Operations Dashboard (`/admin`):** 1-click sample catalog seeder into DynamoDB, forms to add movies and showtimes, revenue/ticket analytics, and live AWS connectivity status.
- **Beginner-Friendly Local Demo Fallback:** If AWS credentials or DynamoDB tables are not yet configured locally, `app.py` gracefully falls back to an in-memory demo store so you can test the entire website immediately.

---

## 2. Folder Structure

All HTML templates (with embedded CSS and JavaScript) live inside `templates/`, all Python backend code lives inside `app.py`, and there is **no** separate `static/` folder.

```text
movie magic/
├── app.py                   # Complete Flask backend + Boto3 DynamoDB & SNS integration
├── requirements.txt         # Python dependencies (Flask, Boto3, Gunicorn, Werkzeug)
├── README.md                # Complete documentation & AWS setup/deployment guide
└── templates/
    ├── base.html            # Shared dark cinema theme, navbar, footer & responsive layout
    ├── index.html           # Home page with hero spotlight, smart filters & movie grid
    ├── movie_details.html   # Movie details, cast/credits & date-filtered showtimes
    ├── booking.html         # Interactive seat map, Smart Seat Assistant & checkout
    ├── confirmation.html    # Printable E-Ticket pass & SVG ticket code
    ├── my_bookings.html     # Lookup tickets & cancel bookings
    ├── login.html           # Tabbed Sign In / Create Account page
    └── admin.html           # Admin dashboard, 1-click DynamoDB seeder & AWS status
```

---

## 3. DynamoDB Database Design

Movie Magic uses **4 dedicated Amazon DynamoDB tables**. All tables use **On-Demand** capacity mode (ideal for beginners and unpredictable traffic).

| # | Table Name | Partition Key (PK) | Key Type | Purpose |
|---|---|---|---|---|
| 1 | `MovieMagic_Users` | `email` | String (`S`) | Stores registered users and hashed passwords |
| 2 | `MovieMagic_Movies` | `movie_id` | String (`S`) | Stores movie catalog metadata and base pricing |
| 3 | `MovieMagic_Showtimes` | `showtime_id` | String (`S`) | Stores theater schedules, tier prices, `booked_seats`, and `version` |
| 4 | `MovieMagic_Bookings` | `booking_id` | String (`S`) | Stores confirmed/cancelled ticket reservations & SNS status |

### Table Schemas & Sample Items

#### 1. `MovieMagic_Users`
- **Partition Key:** `email` (String)
- **Attributes:** `user_id` (String), `name` (String), `phone` (String), `password_hash` (String), `role` (String: `"user"` or `"admin"`), `created_at` (String ISO-8601)

#### 2. `MovieMagic_Movies`
- **Partition Key:** `movie_id` (String)
- **Attributes:** `title` (String), `genre` (String), `language` (String), `duration_mins` (Number), `rating` (String), `certificate` (String), `release_date` (String), `director` (String), `cast` (List), `description` (String), `poster_color` (String), `poster_url` (String), `status` (String: `"now_showing"` or `"coming_soon"`), `base_price` (Number)

#### 3. `MovieMagic_Showtimes`
- **Partition Key:** `showtime_id` (String)
- **Attributes:** `movie_id` (String), `theater_name` (String), `location` (String), `screen_name` (String), `show_date` (String), `show_time` (String), `format` (String), `price_classic` (Number), `price_premium` (Number), `price_vip` (Number), `booked_seats` (List of Strings, e.g. `["D5", "D6"]`), `version` (Number — used for optimistic concurrency control)

#### 4. `MovieMagic_Bookings`
- **Partition Key:** `booking_id` (String)
- **Attributes:** `user_email` (String), `user_name` (String), `user_phone` (String), `movie_id` (String), `movie_title` (String), `showtime_id` (String), `theater_name` (String), `screen_name` (String), `format` (String), `show_date` (String), `show_time` (String), `seats` (List of Strings), `seat_count` (Number), `ticket_subtotal` (Number), `convenience_fee` (Number), `total_amount` (Number), `payment_status` (String: `"CONFIRMED"` or `"CANCELLED"`), `sns_notified` (Boolean), `created_at` (String)

---

## 4. How to Create DynamoDB Tables Manually in AWS Console

Repeat these steps for each of the 4 tables above in your chosen AWS Region (for example, `us-east-1`):

1. Sign in to the **AWS Management Console** and search for **DynamoDB**.
2. Verify the region in the top-right corner matches your app's `AWS_REGION` (default: `us-east-1`).
3. Click **Tables** in the left sidebar → click **Create table**.
4. Enter the exact **Table name** and **Partition key** from the list below (leave Sort key empty):
   - Table 1: Name = `MovieMagic_Users` | Partition key = `email` (`String`)
   - Table 2: Name = `MovieMagic_Movies` | Partition key = `movie_id` (`String`)
   - Table 3: Name = `MovieMagic_Showtimes` | Partition key = `showtime_id` (`String`)
   - Table 4: Name = `MovieMagic_Bookings` | Partition key = `booking_id` (`String`)
5. Under **Table settings**, select **Customize settings** → **On-demand** capacity (or keep Default settings).
6. Click **Create table** and wait ~10 seconds until the status becomes **Active**.
7. Once the Flask app is running, open `http://<your-server>:5000/admin` and click **Seed Sample Movies & Showtimes** to populate `MovieMagic_Movies` and `MovieMagic_Showtimes` automatically via Boto3!

---

## 5. Amazon SNS Setup (Ticket Notifications)

1. Open **Amazon SNS** in the AWS Console (same region as DynamoDB).
2. Click **Topics** → **Create topic**.
3. Choose **Standard** type, name it `MovieMagicNotifications`, and click **Create topic**.
4. Copy the generated **Topic ARN** (e.g., `arn:aws:sns:us-east-1:123456789012:MovieMagicNotifications`).
5. Click **Create subscription**:
   - **Protocol:** `Email` (or `SMS`)
   - **Endpoint:** Your email address (or phone number)
6. Open your inbox and click **Confirm subscription** in the AWS confirmation email.
7. Set `SNS_TOPIC_ARN` in your environment variables before starting `app.py`.

---

## 6. AWS IAM Configuration

Following least-privilege best practices, create a custom IAM Policy allowing access only to the 4 Movie Magic DynamoDB tables and your SNS topic.

### Custom IAM Policy JSON (`MovieMagicAppPolicy`)
Replace `<REGION>` and `<ACCOUNT_ID>` with your AWS region and 12-digit account ID:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "MovieMagicDynamoDBAccess",
      "Effect": "Allow",
      "Action": [
        "dynamodb:DescribeTable",
        "dynamodb:GetItem",
        "dynamodb:PutItem",
        "dynamodb:UpdateItem",
        "dynamodb:Scan",
        "dynamodb:Query"
      ],
      "Resource": [
        "arn:aws:dynamodb:<REGION>:<ACCOUNT_ID>:table/MovieMagic_Users",
        "arn:aws:dynamodb:<REGION>:<ACCOUNT_ID>:table/MovieMagic_Movies",
        "arn:aws:dynamodb:<REGION>:<ACCOUNT_ID>:table/MovieMagic_Showtimes",
        "arn:aws:dynamodb:<REGION>:<ACCOUNT_ID>:table/MovieMagic_Bookings"
      ]
    },
    {
      "Sid": "MovieMagicSNSPublish",
      "Effect": "Allow",
      "Action": [
        "sns:Publish"
      ],
      "Resource": "arn:aws:sns:<REGION>:<ACCOUNT_ID>:MovieMagicNotifications"
    }
  ]
}
```

### Option A: IAM Role for Amazon EC2 (Recommended for Production)
1. Go to **IAM → Roles → Create role**.
2. Trusted entity type: **AWS service** → Use case: **EC2**.
3. Attach `MovieMagicAppPolicy`.
4. Name the role `MovieMagicEC2Role` and attach it to your EC2 instance. (No hardcoded AWS access keys needed on the server!)

### Option B: IAM User for Local Development
1. Go to **IAM → Users → Create user**, attach `MovieMagicAppPolicy`, and generate an **Access Key** under **Security credentials**.
2. Export `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, and `AWS_REGION` in your terminal before running `app.py`.

---

## 7. Running Locally

### 1. Install Dependencies
```bash
pip install -r requirements.txt
```

### 2. Run in Local Demo Mode (No AWS Setup Needed)
```bash
python app.py
```
Open `http://127.0.0.1:5000` in your browser. The navbar badge will show **Demo Mode**.

### 3. Run Connected to AWS DynamoDB & SNS
Set your environment variables:
```bash
# Linux / macOS
export AWS_REGION=us-east-1
export AWS_ACCESS_KEY_ID=YOUR_KEY
export AWS_SECRET_ACCESS_KEY=YOUR_SECRET
export SNS_TOPIC_ARN=arn:aws:sns:us-east-1:123456789012:MovieMagicNotifications
export FLASK_SECRET_KEY=replace-with-strong-random-secret
python app.py
```

```powershell
# Windows PowerShell
$env:AWS_REGION="us-east-1"
$env:AWS_ACCESS_KEY_ID="YOUR_KEY"
$env:AWS_SECRET_ACCESS_KEY="YOUR_SECRET"
$env:SNS_TOPIC_ARN="arn:aws:sns:us-east-1:123456789012:MovieMagicNotifications"
python app.py
```

---

## 8. Deploying to Amazon EC2

1. **Launch an EC2 Instance:**
   - AMI: **Ubuntu Server 24.04 LTS** (or Amazon Linux 2023)
   - Instance type: `t2.micro` or `t3.micro` (Free Tier eligible)
   - **IAM Instance Profile:** Attach `MovieMagicEC2Role`
   - **Security Group Inbound Rules:**
     - `SSH (22)` from your IP
     - `Custom TCP (5000)` from `0.0.0.0/0` (or `HTTP (80)` if fronting with Nginx)

2. **SSH into EC2 & Install Dependencies:**
   ```bash
   sudo apt update && sudo apt install -y python3-pip python3-venv git
   git clone <your-repo-url> movie-magic
   cd movie-magic
   python3 -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   ```

3. **Set Environment Variables & Start with Gunicorn:**
   ```bash
   export AWS_REGION=us-east-1
   export SNS_TOPIC_ARN="arn:aws:sns:us-east-1:123456789012:MovieMagicNotifications"
   export FLASK_SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
   export FORCE_AWS=true

   gunicorn --bind 0.0.0.0:5000 --workers 3 app:app
   ```

4. **Verify Health & Seed Data:**
   - Check health endpoint: `http://<EC2_PUBLIC_IP>:5000/health`
   - Visit `http://<EC2_PUBLIC_IP>:5000/admin` and click **Seed Sample Movies & Showtimes**.
