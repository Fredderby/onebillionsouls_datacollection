"""Sunday attendance data collection form.

A deliberately small Flask app: one page, one hierarchy endpoint, one submit endpoint.
All configuration comes from .env; the zone/region/division tree comes from zones.py.
"""

import csv
import hmac
import io
import os
import re
import secrets
from datetime import date

import mysql.connector
from dotenv import load_dotenv
from flask import (
    Flask,
    Response,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

from zones import ZONE_STRUCTURE, get_divisions_by_region, get_regions_by_zone

load_dotenv()

REPORTING_DATE = date(2026, 11, 29)
REPORTING_LABEL = "Sunday, 29 November 2026"

app = Flask(__name__)
# A stable key is only needed for signed cookies; real admin access is gated
# by ADMIN_USER / ADMIN_PASSWORD / SECRET_KEY below.
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

DB_KEYS = ("DB_HOST", "DB_PORT", "DB_USER", "DB_PASSWORD", "DB_NAME")
DB_CONFIG = {
    "host": os.getenv("DB_HOST"),
    "port": int(os.getenv("DB_PORT") or 3306),
    "user": os.getenv("DB_USER"),
    "password": os.getenv("DB_PASSWORD"),
    "database": os.getenv("DB_NAME"),
}
CAMPUS_DB_NAME = os.getenv("CAMPUS_DB_NAME") or "campusouls"

INTEGER_FIELDS = (
    "total_locations",
    "total_pastors",
    "workers_brothers",
    "workers_sisters",
    "adults_male",
    "adults_female",
    "youths_male",
    "youths_female",
    "ypf_male",
    "ypf_female",
    "children_boys",
    "children_girls",
    "online_male",
    "online_female",
)

SELECT_FIELDS = ("zone", "region", "division")
OPTIONAL_INTEGER_FIELDS = (
    "ypf_male",
    "ypf_female",
    "online_male",
    "online_female",
)
ALL_FIELDS = SELECT_FIELDS + INTEGER_FIELDS
LEGACY_IGNORED_FIELDS = {"campus_male", "campus_female", "total_workers"}

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS attendance_reports (
    id              INT AUTO_INCREMENT PRIMARY KEY,
    zone            VARCHAR(120) NOT NULL,
    region          VARCHAR(120) NOT NULL,
    division        VARCHAR(120) NOT NULL,
    total_locations INT NOT NULL,
    total_pastors   INT NOT NULL,
    total_workers   INT NOT NULL,
    workers_brothers INT NOT NULL DEFAULT 0,
    workers_sisters  INT NOT NULL DEFAULT 0,
    adults_male     INT NOT NULL,
    adults_female   INT NOT NULL,
    youths_male     INT NOT NULL,
    youths_female   INT NOT NULL,
    ypf_male        INT NOT NULL,
    ypf_female      INT NOT NULL,
    campus_male     INT NOT NULL,
    campus_female   INT NOT NULL,
    children_boys   INT NOT NULL,
    children_girls  INT NOT NULL,
    online_male     INT NOT NULL DEFAULT 0,
    online_female   INT NOT NULL DEFAULT 0,
    reporting_date  DATE NOT NULL,
    submitted_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uniq_attendance_report_division (reporting_date, zone, region, division)
)
"""

DUPLICATE_INDEX_NAME = "uniq_attendance_report_division"
DUPLICATE_REPORT_MESSAGE = (
    "This division has already submitted a report for this date. "
    "Please contact the admin if you need to correct it."
)
EXISTING_REPORT_SQL = """
SELECT id FROM attendance_reports
WHERE zone = %s AND region = %s AND division = %s AND reporting_date = %s
LIMIT 1
"""

DELETE_REPORT_SQL = "DELETE FROM attendance_reports WHERE id = %s"

INSERT_SQL = """
INSERT INTO attendance_reports (
    zone, region, division,
    total_locations, total_pastors,
    workers_brothers, workers_sisters,
    adults_male, adults_female,
    youths_male, youths_female,
    ypf_male, ypf_female,
    campus_male, campus_female,
    children_boys, children_girls,
    online_male, online_female,
    total_workers, reporting_date
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 0, 0, %s, %s, %s, %s, %s, %s)
"""

REQUIRED_COLUMN_DDL = {
    "total_locations": "INT NOT NULL DEFAULT 0",
    "total_pastors": "INT NOT NULL DEFAULT 0",
    "total_workers": "INT NOT NULL DEFAULT 0",
    "workers_brothers": "INT NOT NULL DEFAULT 0",
    "workers_sisters": "INT NOT NULL DEFAULT 0",
    "adults_male": "INT NOT NULL DEFAULT 0",
    "adults_female": "INT NOT NULL DEFAULT 0",
    "youths_male": "INT NOT NULL DEFAULT 0",
    "youths_female": "INT NOT NULL DEFAULT 0",
    "ypf_male": "INT NOT NULL DEFAULT 0",
    "ypf_female": "INT NOT NULL DEFAULT 0",
    "campus_male": "INT NOT NULL DEFAULT 0",
    "campus_female": "INT NOT NULL DEFAULT 0",
    "children_boys": "INT NOT NULL DEFAULT 0",
    "children_girls": "INT NOT NULL DEFAULT 0",
    "online_male": "INT NOT NULL DEFAULT 0",
    "online_female": "INT NOT NULL DEFAULT 0",
}


def get_connection():
    """Open a MySQL connection, raising a clear error if .env is incomplete."""
    missing = [key for key in DB_KEYS if not os.getenv(key)]
    if missing:
        raise RuntimeError(
            "Missing database configuration: " + ", ".join(missing)
        )
    return mysql.connector.connect(**DB_CONFIG)


def ensure_unique_report_index(cursor):
    """Add the one-report-per-division index without deleting existing data."""
    cursor.execute(
        """SELECT COUNT(*) FROM information_schema.STATISTICS
           WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND INDEX_NAME = %s""",
        (DB_CONFIG["database"], "attendance_reports", DUPLICATE_INDEX_NAME),
    )
    if cursor.fetchone()[0]:
        return True

    cursor.execute(
        """SELECT COUNT(*) FROM (
               SELECT 1 FROM attendance_reports
               GROUP BY reporting_date, zone, region, division
               HAVING COUNT(*) > 1
           ) AS duplicate_divisions"""
    )
    if cursor.fetchone()[0]:
        app.logger.warning(
            "Unique report index not created: duplicate divisions already exist."
        )
        return False

    cursor.execute(
        f"ALTER TABLE attendance_reports ADD UNIQUE KEY {DUPLICATE_INDEX_NAME} "
        "(reporting_date, zone, region, division)"
    )
    return True


def get_campus_connection():
    """Open the campus fellowship database with the same MySQL credentials."""
    missing = [key for key in DB_KEYS[:4] if not os.getenv(key)]
    if missing:
        raise RuntimeError(
            "Missing database configuration: " + ", ".join(missing)
        )
    config = dict(DB_CONFIG)
    config["database"] = CAMPUS_DB_NAME
    return mysql.connector.connect(**config)


def init_db():
    """Create the table on startup; keep the app usable if the DB is offline."""
    try:
        connection = get_connection()
        try:
            cursor = connection.cursor()
            cursor.execute(CREATE_TABLE_SQL)
            # Older versions stored combined or fewer columns; add the new
            # split columns without disturbing any existing rows.
            cursor.execute(
                """SELECT COLUMN_NAME FROM information_schema.COLUMNS
                   WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s""",
                (DB_CONFIG["database"], "attendance_reports"),
            )
            existing_columns = {row[0] for row in cursor.fetchall()}
            if "total_online" in existing_columns:
                cursor.execute(
                    "ALTER TABLE attendance_reports "
                    "MODIFY COLUMN total_online INT NOT NULL DEFAULT 0"
                )
            for column, definition in REQUIRED_COLUMN_DDL.items():
                if column not in existing_columns:
                    cursor.execute(
                        f"ALTER TABLE attendance_reports "
                        f"ADD COLUMN {column} {definition}"
                    )
            ensure_unique_report_index(cursor)
            connection.commit()
            cursor.close()
        finally:
            connection.close()
    except Exception as exc:  # noqa: BLE001 - startup must never hard-fail
        app.logger.warning("Database not available at startup: %s", exc)


def read_payload():
    """Accept JSON (browser) or form-encoded data (curl / plain HTML clients)."""
    if request.is_json:
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}
    return request.form.to_dict()


def validate(payload):
    """Return (clean_values, errors). Optional counts default to zero."""
    errors = {}
    values = {}

    for key in payload:
        if key not in ALL_FIELDS and key not in LEGACY_IGNORED_FIELDS:
            errors[key] = "Unexpected field."

    zone = str(payload.get("zone") or "").strip()
    region = str(payload.get("region") or "").strip()
    division = str(payload.get("division") or "").strip()

    if not zone:
        errors["zone"] = "Please select your zone."
    elif zone not in ZONE_STRUCTURE:
        errors["zone"] = "Select a valid zone."

    if not region:
        errors["region"] = "Please select your region."
    elif zone in ZONE_STRUCTURE and zone not in errors:
        if region not in get_regions_by_zone(zone):
            errors["region"] = "Select a valid region for this zone."

    if not division:
        errors["division"] = "Please select your division."
    elif zone in ZONE_STRUCTURE and region and "region" not in errors:
        if division not in get_divisions_by_region(zone, region):
            errors["division"] = "Select a valid division for this region."

    for key in SELECT_FIELDS:
        if key not in errors:
            values[key] = {"zone": zone, "region": region, "division": division}[key]

    for key in INTEGER_FIELDS:
        raw_value = payload.get(key)
        raw = "" if raw_value is None else str(raw_value).strip()
        if raw == "":
            if key in OPTIONAL_INTEGER_FIELDS:
                values[key] = 0
            else:
                errors[key] = "This field is required."
        elif not re.fullmatch(r"[0-9]+", raw):
            errors[key] = "Enter a whole number of 0 or more."
        else:
            values[key] = int(raw)

    return values, errors


@app.route("/")
def index():
    return render_template(
        "index.html",
        reporting_date=REPORTING_LABEL,
        reporting_iso=REPORTING_DATE.isoformat(),
    )


@app.route("/logo")
def logo():
    """Serve the crest from the project root, tolerant of .jpg / .JPG casing."""
    for filename in ("logo.jpg", "logo.JPG"):
        path = os.path.join(app.root_path, filename)
        if os.path.isfile(path):
            return send_file(path, mimetype="image/jpeg")
    return "", 404


@app.route("/api/hierarchy")
def hierarchy():
    return jsonify(ZONE_STRUCTURE)


@app.route("/submit", methods=["POST"])
def submit():
    values, errors = validate(read_payload())
    if errors:
        return jsonify({"ok": False, "errors": errors}), 400

    total_workers = values["workers_brothers"] + values["workers_sisters"]
    params = [values[key] for key in ALL_FIELDS] + [
        total_workers,
        REPORTING_DATE.isoformat(),
    ]

    connection = None
    cursor = None
    try:
        connection = get_connection()
        cursor = connection.cursor()
        cursor.execute(
            EXISTING_REPORT_SQL,
            (
                values["zone"],
                values["region"],
                values["division"],
                REPORTING_DATE.isoformat(),
            ),
        )
        if cursor.fetchone() is not None:
            return (
                jsonify({"ok": False, "message": DUPLICATE_REPORT_MESSAGE}),
                409,
            )

        cursor.execute(INSERT_SQL, tuple(params))
        new_id = cursor.lastrowid
        connection.commit()
        return jsonify({"ok": True, "id": new_id}), 201
    except Exception as exc:  # noqa: BLE001 - never leak DB details to the client
        if connection is not None:
            try:
                connection.rollback()
            except Exception:  # noqa: BLE001
                pass
        if getattr(exc, "errno", None) == 1062:
            return (
                jsonify({"ok": False, "message": DUPLICATE_REPORT_MESSAGE}),
                409,
            )
        app.logger.exception("Failed to save submission: %s", exc)
        return (
            jsonify(
                {
                    "ok": False,
                    "message": "We could not save your report right now. Please try again.",
                }
            ),
            500,
        )
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:  # noqa: BLE001
                pass
        if connection is not None:
            try:
                connection.close()
            except Exception:  # noqa: BLE001
                pass


# ---------- Admin area ----------

REPORT_COLUMNS = (
    "id", "zone", "region", "division", "reporting_date", "submitted_at",
    "total_locations", "total_pastors",
    "workers_brothers", "workers_sisters", "total_workers",
    "adults_male", "adults_female", "youths_male", "youths_female",
    "ypf_male", "ypf_female",
    "children_boys", "children_girls", "online_male", "online_female",
)

CSV_HEADERS = (
    "zone", "region", "division", "reporting_date", "submitted_at",
    "church_locations", "pastors",
    "workers_brothers", "workers_sisters", "workers_total",
    "adults_male", "adults_female", "youths_male", "youths_female",
    "ypf_male", "ypf_female",
    "children_boys", "children_girls", "online_male", "online_female",
)

CAMPUS_REPORT_COLUMNS = (
    "id", "zone", "region", "division", "institution_name",
    "total_pastors", "campus_brothers", "campus_sisters",
    "children_boys", "children_girls", "online_male", "online_female",
    "reporting_date", "submitted_at",
)

CAMPUS_CSV_HEADERS = (
    "zone", "region", "division", "institution_name",
    "reporting_date", "submitted_at", "pastors",
    "campus_brothers", "campus_sisters",
    "children_boys", "children_girls", "online_male", "online_female",
)


def fetch_campus_reports():
    """Return one row per campus institution for the reporting date."""
    columns = ", ".join(CAMPUS_REPORT_COLUMNS)
    connection = None
    try:
        connection = get_campus_connection()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            f"""SELECT {columns} FROM attendance_reports
                WHERE reporting_date = %s
                ORDER BY zone, region, division, institution_name, id""",
            (REPORTING_DATE.isoformat(),),
        )
        rows = cursor.fetchall()
        cursor.close()
        return rows
    except Exception as exc:  # noqa: BLE001 - the route shows a clear error state
        app.logger.warning("Could not load campus reports: %s", exc)
        raise
    finally:
        if connection is not None:
            try:
                connection.close()
            except Exception:  # noqa: BLE001
                pass


SUMMARY_SUM_FIELDS = (
    "total_locations",
    "total_pastors",
    "workers_brothers",
    "workers_sisters",
    "total_workers",
    "adults_male",
    "adults_female",
    "youths_male",
    "youths_female",
    "ypf_male",
    "ypf_female",
    "children_boys",
    "children_girls",
    "online_male",
    "online_female",
)

WORKFORCE_METRICS = (
    {"key": "reports", "label": "Reports", "title": "Submitted reports"},
    {"key": "total_locations", "label": "Locations", "title": "Church locations"},
    {"key": "total_pastors", "label": "Pastors", "title": "Pastors"},
    {"key": "workers_brothers", "label": "W. Brothers", "title": "Church workers — Brothers"},
    {"key": "workers_sisters", "label": "W. Sisters", "title": "Church workers — Sisters"},
    {"key": "total_workers", "label": "W. Total", "title": "Church workers — Total"},
)

MEMBERSHIP_METRICS = (
    {"key": "adults_male", "label": "Adults M", "title": "Adults — Male"},
    {"key": "adults_female", "label": "Adults F", "title": "Adults — Female"},
    {"key": "youths_male", "label": "Youths M", "title": "Youths — Male"},
    {"key": "youths_female", "label": "Youths F", "title": "Youths — Female"},
    {"key": "ypf_male", "label": "YPF M", "title": "YPF — Male"},
    {"key": "ypf_female", "label": "YPF F", "title": "YPF — Female"},
    {"key": "children_boys", "label": "Children B", "title": "Children — Boys"},
    {"key": "children_girls", "label": "Children G", "title": "Children — Girls"},
    {"key": "online_male", "label": "Online M", "title": "Online — Male"},
    {"key": "online_female", "label": "Online F", "title": "Online — Female"},
    {"key": "in_person", "label": "In person", "title": "In-person attendance"},
    {"key": "online_total", "label": "Online total", "title": "Online attendance"},
    {"key": "grand_total", "label": "Grand total", "title": "Grand total"},
)

SUMMARY_METRICS = WORKFORCE_METRICS + MEMBERSHIP_METRICS

# Combined tab uses two focused tables instead of the all-in-one summary table.
COMBINED_WORKFORCE_METRICS = (
    {"key": "total_locations", "label": "Locations", "title": "Church locations"},
    {"key": "total_pastors", "label": "Pastors", "title": "Pastors"},
    {"key": "workers_brothers", "label": "W. Brothers", "title": "Church workers — Brothers"},
    {"key": "workers_sisters", "label": "W. Sisters", "title": "Church workers — Sisters"},
    {"key": "total_workers", "label": "W. Total", "title": "Church workers — Total"},
)

COMBINED_MEMBERSHIP_METRICS = (
    *[
        metric
        for metric in MEMBERSHIP_METRICS
        if metric["key"] not in ("in_person", "online_total", "grand_total")
    ],
    {"key": "campus_male", "label": "Campus M", "title": "Campus — Male"},
    {"key": "campus_female", "label": "Campus F", "title": "Campus — Female"},
    *[
        metric
        for metric in MEMBERSHIP_METRICS
        if metric["key"] in ("in_person", "online_total", "grand_total")
    ],
)

TOTAL_GROUPS = (
    {
        "title": "Workforce & locations",
        "kicker": "01 · Workforce",
        "tone": "accent",
        "metrics": (
            {"key": "total_locations", "label": "Church locations"},
            {"key": "total_pastors", "label": "Pastors"},
            {"key": "workers_brothers", "label": "Workers — Brothers"},
            {"key": "workers_sisters", "label": "Workers — Sisters"},
        ),
    },
    {
        "title": "Adults",
        "kicker": "02 · Adults",
        "tone": "sky",
        "metrics": (
            {"key": "adults_male", "label": "Adults — Male"},
            {"key": "adults_female", "label": "Adults — Female"},
        ),
    },
    {
        "title": "Youths",
        "kicker": "03 · Youths",
        "tone": "ink",
        "metrics": (
            {"key": "youths_male", "label": "Youths — Male"},
            {"key": "youths_female", "label": "Youths — Female"},
        ),
    },
    {
        "title": "YPF",
        "kicker": "04 · YPF",
        "tone": "accent",
        "metrics": (
            {"key": "ypf_male", "label": "YPF — Male"},
            {"key": "ypf_female", "label": "YPF — Female"},
        ),
    },
    {
        "title": "Children",
        "kicker": "05 · Children",
        "tone": "sky",
        "metrics": (
            {"key": "children_boys", "label": "Children — Boys"},
            {"key": "children_girls", "label": "Children — Girls"},
        ),
    },
    {
        "title": "Online attendees",
        "kicker": "06 · Online",
        "tone": "ink",
        "metrics": (
            {"key": "online_male", "label": "Online — Male"},
            {"key": "online_female", "label": "Online — Female"},
        ),
    },
)


def _empty_summary_totals():
    totals = {"reports": 0}
    totals.update({key: 0 for key in SUMMARY_SUM_FIELDS})
    return totals


def _add_summary_row(totals, row):
    totals["reports"] += 1
    for key in SUMMARY_SUM_FIELDS:
        totals[key] += int(row.get(key) or 0)


def _finalise_summary_totals(totals):
    result = dict(totals)
    result["in_person"] = (
        result["adults_male"]
        + result["adults_female"]
        + result["youths_male"]
        + result["youths_female"]
        + result["ypf_male"]
        + result["ypf_female"]
        + result["children_boys"]
        + result["children_girls"]
    )
    result["online_total"] = result["online_male"] + result["online_female"]
    result["grand_total"] = result["in_person"] + result["online_total"]
    return result


def aggregate_reports(rows):
    """Aggregate submitted rows into overall, zone, region and division totals."""
    overall = _empty_summary_totals()
    zones = {}

    for row in rows:
        zone_name = str(row.get("zone") or "")
        region_name = str(row.get("region") or "")
        division_name = str(row.get("division") or "")

        zone = zones.setdefault(
            zone_name,
            {"name": zone_name, "totals": _empty_summary_totals(), "regions": {}},
        )
        region = zone["regions"].setdefault(
            region_name,
            {"name": region_name, "totals": _empty_summary_totals(), "divisions": {}},
        )
        division = region["divisions"].setdefault(
            division_name,
            {"name": division_name, "totals": _empty_summary_totals()},
        )

        for totals in (overall, zone["totals"], region["totals"], division["totals"]):
            _add_summary_row(totals, row)

    zone_list = []
    region_count = 0
    division_count = 0
    for zone in sorted(zones.values(), key=lambda item: item["name"]):
        region_list = []
        for region in sorted(zone["regions"].values(), key=lambda item: item["name"]):
            region_count += 1
            division_list = []
            for division in sorted(
                region["divisions"].values(), key=lambda item: item["name"]
            ):
                division_count += 1
                division_list.append(
                    {
                        "name": division["name"],
                        "totals": _finalise_summary_totals(division["totals"]),
                    }
                )
            region_list.append(
                {
                    "name": region["name"],
                    "totals": _finalise_summary_totals(region["totals"]),
                    "divisions": division_list,
                }
            )
        zone_list.append(
            {
                "name": zone["name"],
                "totals": _finalise_summary_totals(zone["totals"]),
                "regions": region_list,
            }
        )

    return {
        "overall": _finalise_summary_totals(overall),
        "report_count": overall["reports"],
        "zone_count": len(zone_list),
        "region_count": region_count,
        "division_count": division_count,
        "zones": zone_list,
    }


CAMPUS_SUM_FIELDS = (
    "total_pastors",
    "campus_brothers",
    "campus_sisters",
    "children_boys",
    "children_girls",
    "online_male",
    "online_female",
)

# Campus submissions that must consolidate into an existing main division.
CAMPUS_DIVISION_ALIASES = {
    ("Northern Zone", "Nalerigu", "Walewale"): ("Northern Zone", "Nalerigu", "Nalerigu div"),
}


def normalise_campus_rows(rows):
    """Map campus-only division names onto their matching main division."""
    normalised = []
    for row in rows:
        item = dict(row)
        key = (
            str(item.get("zone") or ""),
            str(item.get("region") or ""),
            str(item.get("division") or ""),
        )
        alias = CAMPUS_DIVISION_ALIASES.get(key)
        if alias:
            item["zone"], item["region"], item["division"] = alias
        normalised.append(item)
    return normalised


def _empty_campus_totals():
    totals = {"institutions": 0}
    totals.update({key: 0 for key in CAMPUS_SUM_FIELDS})
    return totals


def _add_campus_row(totals, row):
    totals["institutions"] += 1
    for key in CAMPUS_SUM_FIELDS:
        totals[key] += int(row.get(key) or 0)


def _finalise_campus_totals(totals):
    result = dict(totals)
    result["total_campus"] = totals["campus_brothers"] + totals["campus_sisters"]
    result["in_person"] = (
        result["total_campus"] + totals["children_boys"] + totals["children_girls"]
    )
    result["online_total"] = totals["online_male"] + totals["online_female"]
    result["grand_total"] = result["in_person"] + result["online_total"]
    return result


def aggregate_campus_reports(rows):
    """Aggregate campus institutions into overall, zone, region and division totals."""
    overall = _empty_campus_totals()
    zones = {}

    for row in rows:
        zone_name = str(row.get("zone") or "")
        region_name = str(row.get("region") or "")
        division_name = str(row.get("division") or "")

        zone = zones.setdefault(
            zone_name,
            {"name": zone_name, "totals": _empty_campus_totals(), "regions": {}},
        )
        region = zone["regions"].setdefault(
            region_name,
            {"name": region_name, "totals": _empty_campus_totals(), "divisions": {}},
        )
        division = region["divisions"].setdefault(
            division_name,
            {"name": division_name, "totals": _empty_campus_totals()},
        )

        for totals in (overall, zone["totals"], region["totals"], division["totals"]):
            _add_campus_row(totals, row)

    zone_list = []
    region_count = 0
    division_count = 0
    for zone in sorted(zones.values(), key=lambda item: item["name"]):
        region_list = []
        for region in sorted(zone["regions"].values(), key=lambda item: item["name"]):
            region_count += 1
            division_list = []
            for division in sorted(
                region["divisions"].values(), key=lambda item: item["name"]
            ):
                division_count += 1
                division_list.append(
                    {
                        "name": division["name"],
                        "totals": _finalise_campus_totals(division["totals"]),
                    }
                )
            region_list.append(
                {
                    "name": region["name"],
                    "totals": _finalise_campus_totals(region["totals"]),
                    "divisions": division_list,
                }
            )
        zone_list.append(
            {
                "name": zone["name"],
                "totals": _finalise_campus_totals(zone["totals"]),
                "regions": region_list,
            }
        )

    return {
        "overall": _finalise_campus_totals(overall),
        "campus_count": overall["institutions"],
        "zone_count": len(zone_list),
        "region_count": region_count,
        "division_count": division_count,
        "zones": zone_list,
    }


def _find_or_create(nodes, name, factory):
    for node in nodes:
        if node["name"] == name:
            return node
    node = factory(name)
    nodes.append(node)
    return node


def _merge_campus_into_summary(totals, campus_totals):
    """Combine campus metrics into a main summary totals dict in place."""
    totals["campus_male"] = campus_totals["campus_brothers"]
    totals["campus_female"] = campus_totals["campus_sisters"]
    totals["total_pastors"] += campus_totals["total_pastors"]
    totals["workers_brothers"] += campus_totals["campus_brothers"]
    totals["workers_sisters"] += campus_totals["campus_sisters"]
    totals["total_workers"] = totals["workers_brothers"] + totals["workers_sisters"]
    totals["children_boys"] += campus_totals["children_boys"]
    totals["children_girls"] += campus_totals["children_girls"]
    totals["online_male"] += campus_totals["online_male"]
    totals["online_female"] += campus_totals["online_female"]
    totals["in_person"] += (
        campus_totals["campus_brothers"]
        + campus_totals["campus_sisters"]
        + campus_totals["children_boys"]
        + campus_totals["children_girls"]
    )
    totals["online_total"] = totals["online_male"] + totals["online_female"]
    totals["grand_total"] = totals["in_person"] + totals["online_total"]
    return totals


def aggregate_combined_reports(main_rows, campus_rows):
    """Combine main church reports and campus fellowships into one summary."""
    summary = aggregate_reports(main_rows)
    campus = aggregate_campus_reports(normalise_campus_rows(campus_rows))

    _merge_campus_into_summary(summary["overall"], campus["overall"])

    for campus_zone in campus["zones"]:
        summary_zone = _find_or_create(
            summary["zones"],
            campus_zone["name"],
            lambda name: {
                "name": name,
                "totals": _finalise_summary_totals(_empty_summary_totals()),
                "regions": [],
            },
        )
        _merge_campus_into_summary(summary_zone["totals"], campus_zone["totals"])
        for campus_region in campus_zone["regions"]:
            summary_region = _find_or_create(
                summary_zone["regions"],
                campus_region["name"],
                lambda name: {
                    "name": name,
                    "totals": _finalise_summary_totals(_empty_summary_totals()),
                    "divisions": [],
                },
            )
            _merge_campus_into_summary(
                summary_region["totals"], campus_region["totals"]
            )
            for campus_division in campus_region["divisions"]:
                summary_division = _find_or_create(
                    summary_region["divisions"],
                    campus_division["name"],
                    lambda name: {
                        "name": name,
                        "totals": _finalise_summary_totals(_empty_summary_totals()),
                    },
                )
                _merge_campus_into_summary(
                    summary_division["totals"], campus_division["totals"]
                )

    summary["zones"].sort(key=lambda zone: zone["name"])
    for zone in summary["zones"]:
        zone["totals"].setdefault("campus_male", 0)
        zone["totals"].setdefault("campus_female", 0)
        zone["regions"].sort(key=lambda region: region["name"])
        for region in zone["regions"]:
            region["totals"].setdefault("campus_male", 0)
            region["totals"].setdefault("campus_female", 0)
            region["divisions"].sort(key=lambda division: division["name"])
            for division in region["divisions"]:
                division["totals"].setdefault("campus_male", 0)
                division["totals"].setdefault("campus_female", 0)

    summary["overall"].setdefault("campus_male", 0)
    summary["overall"].setdefault("campus_female", 0)

    summary["zone_count"] = len(summary["zones"])
    summary["region_count"] = sum(len(zone["regions"]) for zone in summary["zones"])
    summary["division_count"] = sum(
        len(region["divisions"])
        for zone in summary["zones"]
        for region in zone["regions"]
    )
    summary["campus_count"] = campus["campus_count"]
    return summary


def csv_cell(value):
    """Keep spreadsheet apps from evaluating a text cell as a formula."""
    text = "" if value is None else str(value)
    if text.startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


PLACEHOLDER_ADMIN_PASSWORDS = {"replace-with-a-strong-password", "changeme", "password"}


def admin_available():
    """Admin stays locked until all three secrets are present and not placeholders."""
    if not all(os.getenv(key) for key in ("ADMIN_USER", "ADMIN_PASSWORD", "SECRET_KEY")):
        return False
    return os.getenv("ADMIN_PASSWORD") not in PLACEHOLDER_ADMIN_PASSWORDS


def secure_compare(left, right):
    """Constant-time comparison that also accepts non-ASCII form input."""
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def admin_csrf_token():
    """Return the signed-in admin's form token, creating it on first use."""
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def is_admin():
    return admin_available() and session.get("admin") is True


def require_admin():
    """Return a redirect response when signed out, otherwise None."""
    if not is_admin():
        return redirect(url_for("admin_login"))
    return None


def fetch_reports(query=""):
    """Return newest-first reports, optionally filtered by location text."""
    query = (query or "").strip()
    columns = ", ".join(REPORT_COLUMNS)
    sql = f"SELECT {columns} FROM attendance_reports"
    params = ()
    if query:
        escaped = query.replace("!", "!!").replace("%", "!%").replace("_", "!_")
        like = f"%{escaped}%"
        sql += " WHERE zone LIKE %s ESCAPE '!' OR region LIKE %s ESCAPE '!' OR division LIKE %s ESCAPE '!'"
        params = (like, like, like)
    sql += " ORDER BY submitted_at DESC, id DESC"

    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(sql, params)
        rows = cursor.fetchall()
        cursor.close()
        return rows
    except Exception as exc:  # noqa: BLE001 - the route shows a clear error state
        app.logger.warning("Could not load reports: %s", exc)
        raise
    finally:
        if connection is not None:
            try:
                connection.close()
            except Exception:  # noqa: BLE001
                pass


def fetch_reports_for_date(reporting_date):
    """Return all reports for one reporting date, grouped in stable order."""
    columns = ", ".join(REPORT_COLUMNS)
    sql = (
        f"SELECT {columns} FROM attendance_reports "
        "WHERE reporting_date = %s "
        "ORDER BY zone, region, division, submitted_at, id"
    )

    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(sql, (reporting_date,))
        rows = cursor.fetchall()
        cursor.close()
        return rows
    except Exception as exc:  # noqa: BLE001 - the route shows a clear error state
        app.logger.warning("Could not load summary reports: %s", exc)
        raise
    finally:
        if connection is not None:
            try:
                connection.close()
            except Exception:  # noqa: BLE001
                pass


def fetch_latest_report_id():
    """Return the highest report id, or zero when the table is empty."""
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor()
        cursor.execute("SELECT COALESCE(MAX(id), 0) FROM attendance_reports")
        latest_id = int(cursor.fetchone()[0])
        cursor.close()
        return latest_id
    finally:
        if connection is not None:
            try:
                connection.close()
            except Exception:  # noqa: BLE001
                pass


def fetch_reports_after_id(after_id):
    """Return report summaries newer than a cursor, oldest first."""
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """SELECT id, zone, region, division, submitted_at
               FROM attendance_reports
               WHERE id > %s
               ORDER BY id""",
            (after_id,),
        )
        rows = cursor.fetchall()
        cursor.close()
        return rows
    except Exception as exc:  # noqa: BLE001 - endpoint reports a clear error
        app.logger.warning("Could not load live report updates: %s", exc)
        raise
    finally:
        if connection is not None:
            try:
                connection.close()
            except Exception:  # noqa: BLE001
                pass


def fetch_submitted_pairs(reporting_date):
    """Return (zone, region, division) tuples submitted for one report date."""
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            """SELECT DISTINCT zone, region, division FROM attendance_reports
               WHERE reporting_date = %s""",
            (reporting_date,),
        )
        pairs = [
            (row["zone"], row["region"], row["division"])
            for row in cursor.fetchall()
        ]
        cursor.close()
        return pairs
    except Exception as exc:  # noqa: BLE001 - the route shows a clear error state
        app.logger.warning("Could not load submitted divisions: %s", exc)
        raise
    finally:
        if connection is not None:
            try:
                connection.close()
            except Exception:  # noqa: BLE001
                pass


def find_defaulters(reporting_date, submitted_pairs):
    """List every division in zones.py absent from submitted_pairs for this date.

    ``reporting_date`` is the date the caller filtered ``submitted_pairs`` by;
    the comparison itself is on the full (zone, region, division) path.
    """
    submitted = {tuple(pair) for pair in submitted_pairs}
    missing = []
    for zone, regions in ZONE_STRUCTURE.items():
        for region, divisions in regions.items():
            for division in divisions:
                if (zone, region, division) not in submitted:
                    missing.append(
                        {"zone": zone, "region": region, "division": division}
                    )
    return missing


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        if not admin_available():
            return (
                render_template(
                    "admin_login.html",
                    error="Admin is not configured. Set ADMIN_USER, ADMIN_PASSWORD and SECRET_KEY in .env.",
                ),
                503,
            )
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        user_ok = secure_compare(username, os.getenv("ADMIN_USER") or "")
        pass_ok = secure_compare(password, os.getenv("ADMIN_PASSWORD") or "")
        if user_ok and pass_ok:
            session.clear()
            session["admin"] = True
            return redirect(url_for("admin"))
        return (
            render_template(
                "admin_login.html", error="Those credentials were not recognised."
            ),
            401,
        )
    if not admin_available():
        return (
            render_template(
                "admin_login.html",
                error="Admin is not configured. Set ADMIN_USER, ADMIN_PASSWORD and SECRET_KEY in .env.",
            ),
            503,
        )
    return render_template("admin_login.html", error=None)


@app.route("/admin/logout", methods=["POST"])
def admin_logout():
    session.clear()
    return redirect(url_for("admin_login"))


@app.route("/admin")
def admin():
    gate = require_admin()
    if gate is not None:
        return gate

    tab = request.args.get("tab", "reports")
    if tab not in ("reports", "defaulters", "summary", "breakdown", "totals", "campus", "combined"):
        tab = "reports"
    query = request.args.get("q", "").strip()

    rows = []
    missing = []
    summary = None
    campus_reports = []
    campus_summary = None
    combined_summary = None
    latest_report_id = 0
    data_error = None
    try:
        latest_report_id = fetch_latest_report_id()
        if tab == "campus":
            campus_reports = fetch_campus_reports()
        elif tab == "combined":
            campus_rows = fetch_campus_reports()
            campus_summary = aggregate_campus_reports(normalise_campus_rows(campus_rows))
            combined_summary = aggregate_combined_reports(
                fetch_reports_for_date(REPORTING_DATE.isoformat()),
                campus_rows,
            )
        elif tab == "reports":
            rows = fetch_reports(query)
        elif tab in ("summary", "breakdown", "totals"):
            summary = aggregate_reports(
                fetch_reports_for_date(REPORTING_DATE.isoformat())
            )
        else:
            pairs = fetch_submitted_pairs(REPORTING_DATE.isoformat())
            missing = find_defaulters(REPORTING_DATE.isoformat(), pairs)
    except Exception as exc:  # noqa: BLE001 - never present stale data as current
        app.logger.warning("Admin data unavailable: %s", exc)
        rows = []
        missing = []
        summary = None
        campus_reports = []
        campus_summary = None
        combined_summary = None
        latest_report_id = 0
        if tab == "campus":
            data_error = "Could not load campus reports. Check the campus database connection and try again."
        else:
            data_error = "Could not load reports. Check the database connection and try again."

    return render_template(
        "admin.html",
        tab=tab,
        query=query,
        rows=rows,
        missing=missing,
        summary=summary,
        summary_metrics=SUMMARY_METRICS,
        combined_workforce_metrics=COMBINED_WORKFORCE_METRICS,
        combined_membership_metrics=COMBINED_MEMBERSHIP_METRICS,
        workforce_metrics=WORKFORCE_METRICS,
        membership_metrics=MEMBERSHIP_METRICS,
        total_groups=TOTAL_GROUPS,
        campus_reports=campus_reports,
        campus_summary=campus_summary,
        campus_zones=campus_summary["zones"] if campus_summary else [],
        campus_regions=[
            region
            for zone in (campus_summary["zones"] if campus_summary else [])
            for region in zone["regions"]
        ],
        campus_divisions=[
            division
            for zone in (campus_summary["zones"] if campus_summary else [])
            for region in zone["regions"]
            for division in region["divisions"]
        ],
        combined_summary=combined_summary,
        combined_regions=[
            region
            for zone in (combined_summary["zones"] if combined_summary else [])
            for region in zone["regions"]
        ],
        latest_report_id=latest_report_id,
        data_error=data_error,
        reporting_date=REPORTING_LABEL,
        csrf_token=admin_csrf_token(),
        deleted=request.args.get("deleted") == "1",
    )


@app.route("/admin/updates")
def admin_updates():
    gate = require_admin()
    if gate is not None:
        return gate

    try:
        after_id = int(request.args.get("after_id", "0"))
    except (TypeError, ValueError):
        after_id = 0
    after_id = max(0, after_id)

    try:
        rows = fetch_reports_after_id(after_id)
    except Exception as exc:  # noqa: BLE001 - expose a safe error to the poller
        app.logger.warning("Admin live updates unavailable: %s", exc)
        return (
            jsonify({"ok": False, "message": "Could not check for new reports."}),
            503,
        )

    reports = [
        {
            "id": row["id"],
            "zone": row["zone"],
            "region": row["region"],
            "division": row["division"],
            "submitted_at": str(row.get("submitted_at") or ""),
        }
        for row in rows
    ]
    latest_id = max([row["id"] for row in rows], default=after_id)
    return jsonify({"ok": True, "latest_id": latest_id, "reports": reports})


@app.route("/admin/reports/<int:report_id>/delete", methods=["POST"])
def admin_delete_report(report_id):
    gate = require_admin()
    if gate is not None:
        return gate

    submitted_token = request.form.get("csrf_token", "")
    expected_token = session.get("csrf_token", "")
    if not expected_token or not secure_compare(submitted_token, expected_token):
        return Response("Invalid form token.", status=400, mimetype="text/plain")

    query = request.form.get("q", "").strip()
    return_tab = "reports"
    connection = None
    try:
        connection = get_connection()
        cursor = connection.cursor()
        cursor.execute(DELETE_REPORT_SQL, (report_id,))
        connection.commit()
        cursor.close()
    except Exception as exc:  # noqa: BLE001 - surface DB errors, never guess success
        app.logger.warning("Could not delete report: %s", exc)
        return Response(
            "Could not delete report. Check the database connection and try again.",
            status=503,
            mimetype="text/plain",
        )
    finally:
        if connection is not None:
            try:
                connection.close()
            except Exception:  # noqa: BLE001
                pass

    return redirect(url_for("admin", tab=return_tab, q=query, deleted=1))


@app.route("/admin/export.csv")
def admin_export():
    gate = require_admin()
    if gate is not None:
        return gate

    query = request.args.get("q", "").strip()
    tab = request.args.get("tab", "reports")
    try:
        if tab == "campus":
            rows = fetch_campus_reports()
            headers = CAMPUS_CSV_HEADERS
            columns = CAMPUS_REPORT_COLUMNS[4:]
            filename = "campus-reports.csv"
        else:
            rows = fetch_reports(query)
            headers = CSV_HEADERS
            columns = REPORT_COLUMNS[1:]
            filename = "membership-reports.csv"
    except Exception as exc:  # noqa: BLE001
        app.logger.warning("Admin export unavailable: %s", exc)
        label = "campus reports" if tab == "campus" else "reports"
        return Response(
            f"Could not load {label}. Check the database connection and try again.",
            status=503,
            mimetype="text/plain",
        )
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(headers)
    for row in rows:
        writer.writerow(
            [csv_cell(row.get(column, "")) for column in columns]
        )

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


init_db()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT") or 5000), debug=True)
