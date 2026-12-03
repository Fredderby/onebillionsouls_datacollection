import csv
import io
import os
import re
import unittest
from unittest.mock import patch

import app as attendance_app
from zones import ZONE_STRUCTURE


CREDENTIALS = {
    "SECRET_KEY": "unit-test-secret-key",
    "ADMIN_USER": "admin",
    "ADMIN_PASSWORD": "correct-horse",
}

SAMPLE_ROW = {
    "id": 7,
    "zone": "Greater Accra Zone",
    "region": "Kasoa",
    "division": "Weija",
    "reporting_date": "2026-11-29",
    "submitted_at": "2026-11-26 18:00:00",
    "total_locations": 2,
    "total_pastors": 3,
    "workers_brothers": 5,
    "workers_sisters": 3,
    "total_workers": 8,
    "adults_male": 20,
    "adults_female": 22,
    "youths_male": 4,
    "youths_female": 5,
    "ypf_male": 0,
    "ypf_female": 0,
    "campus_male": 0,
    "campus_female": 0,
    "children_boys": 6,
    "children_girls": 7,
    "online_male": 1,
    "online_female": 2,
}


def division_count():
    return sum(
        len(divisions)
        for regions in ZONE_STRUCTURE.values()
        for divisions in regions.values()
    )


class DefaulterTests(unittest.TestCase):
    def test_accra_metro_divisions_are_updated(self):
        divisions = ZONE_STRUCTURE["Greater Accra Zone"]["Accra Metro"]

        self.assertNotIn("La-Osu", divisions)
        self.assertIn("Burma Camp", divisions)
        self.assertIn("Labone", divisions)

    def test_walewale_is_not_in_the_hierarchy(self):
        self.assertNotIn("Walewale", ZONE_STRUCTURE["Northern Zone"]["Nalerigu"])

    def test_senfi_ofoase_kokoben_is_under_obuasi(self):
        self.assertIn(
            "Senfi Ofoase Kokoben",
            ZONE_STRUCTURE["Ashanti Zone A"]["Obuasi"],
        )

    def test_asikuma_is_not_in_the_hierarchy(self):
        self.assertNotIn(
            "Asikuma", ZONE_STRUCTURE["Central-Western Zone"]["Cape Coast"]
        )

    def test_lists_every_division_when_nothing_was_submitted(self):
        missing = attendance_app.find_defaulters("2026-11-29", [])

        self.assertEqual(len(missing), division_count())
        self.assertEqual(
            missing[0],
            {"zone": "Central-Western Zone", "region": "Tarkwa", "division": "Tarkwa div"},
        )

    def test_excludes_a_division_that_did_submit(self):
        submitted = [("Greater Accra Zone", "Kasoa", "Weija")]

        missing = attendance_app.find_defaulters("2026-11-29", submitted)

        paths = [(row["zone"], row["region"], row["division"]) for row in missing]
        self.assertEqual(len(missing), division_count() - 1)
        self.assertNotIn(submitted[0], paths)


class AdminAuthTests(unittest.TestCase):
    def setUp(self):
        self.client = attendance_app.app.test_client()
        self.env = patch.dict(os.environ, CREDENTIALS)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.latest = patch.object(
            attendance_app, "fetch_latest_report_id", return_value=0
        )
        self.latest.start()
        self.addCleanup(self.latest.stop)

    def test_admin_redirects_to_login_when_signed_out(self):
        response = self.client.get("/admin")

        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login", response.headers["Location"])

    def test_login_page_renders(self):
        response = self.client.get("/admin/login")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Admin sign in", response.data)

    def test_login_page_has_a_password_visibility_toggle(self):
        response = self.client.get("/admin/login")

        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('id="passwordToggle"', html)
        self.assertIn('aria-controls="password"', html)
        self.assertIn('aria-label="Show password"', html)
        self.assertIn('aria-pressed="false"', html)
        self.assertIn("/static/login.js", html)

    def test_login_page_shows_setup_message_when_secrets_are_missing(self):
        with patch.dict(
            os.environ,
            {"ADMIN_USER": "", "ADMIN_PASSWORD": "", "SECRET_KEY": ""},
        ):
            response = self.client.get("/admin/login")

        self.assertEqual(response.status_code, 503)
        self.assertIn(b"Admin is not configured", response.data)

    def test_placeholder_password_keeps_admin_locked(self):
        with patch.dict(os.environ, {"ADMIN_PASSWORD": "replace-with-a-strong-password"}):
            response = self.client.post(
                "/admin/login",
                data={
                    "username": "admin",
                    "password": "replace-with-a-strong-password",
                },
            )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(self.client.get("/admin").status_code, 302)

    def test_missing_secrets_revoke_an_existing_session(self):
        self.client.post(
            "/admin/login",
            data={"username": "admin", "password": "correct-horse"},
        )
        self.assertEqual(self.client.get("/admin").status_code, 200)

        with patch.dict(
            os.environ,
            {"ADMIN_USER": "", "ADMIN_PASSWORD": "", "SECRET_KEY": ""},
        ):
            response = self.client.get("/admin")

        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login", response.headers["Location"])

    def test_wrong_credentials_do_not_create_a_session(self):
        response = self.client.post(
            "/admin/login",
            data={"username": "admin", "password": "wrong"},
        )

        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.client.get("/admin").status_code, 302)

    def test_non_ascii_username_returns_401_instead_of_a_server_error(self):
        response = self.client.post(
            "/admin/login",
            data={"username": "admín", "password": "correct-horse"},
        )

        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.client.get("/admin").status_code, 302)

    def test_valid_credentials_create_a_session(self):
        response = self.client.post(
            "/admin/login",
            data={"username": "admin", "password": "correct-horse"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get("/admin").status_code, 200)

    def test_logout_clears_the_session(self):
        self.client.post(
            "/admin/login",
            data={"username": "admin", "password": "correct-horse"},
        )

        self.client.post("/admin/logout")

        self.assertEqual(self.client.get("/admin").status_code, 302)

    def test_export_redirects_when_signed_out(self):
        response = self.client.get("/admin/export.csv")

        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login", response.headers["Location"])

    def test_live_updates_redirect_when_signed_out(self):
        response = self.client.get("/admin/updates?after_id=0")

        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login", response.headers["Location"])

    def test_live_updates_return_only_reports_after_the_cursor(self):
        self.client.post(
            "/admin/login",
            data={"username": "admin", "password": "correct-horse"},
        )
        latest = {
            "id": 42,
            "zone": "Ashanti Zone A",
            "region": "Kumasi South",
            "division": "Kumasi South div",
            "submitted_at": "2026-11-30 11:00:00",
        }

        with patch.object(
            attendance_app, "fetch_reports_after_id", return_value=[latest]
        ) as fetch:
            response = self.client.get("/admin/updates?after_id=41")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["latest_id"], 42)
        self.assertEqual(response.json["reports"][0]["division"], "Kumasi South div")
        fetch.assert_called_once_with(41)

    def test_export_writes_csv_when_signed_in(self):
        self.client.post(
            "/admin/login",
            data={"username": "admin", "password": "correct-horse"},
        )

        with patch.object(attendance_app, "fetch_reports", return_value=[SAMPLE_ROW]):
            response = self.client.get("/admin/export.csv")

        self.assertEqual(response.status_code, 200)
        self.assertIn("text/csv", response.content_type)
        self.assertIn("attachment", response.headers["Content-Disposition"])
        text = response.get_data(as_text=True)
        self.assertIn("zone,region,division", text)
        self.assertIn("Greater Accra Zone,Kasoa,Weija", text)

    def test_export_header_matches_data_columns(self):
        self.client.post(
            "/admin/login",
            data={"username": "admin", "password": "correct-horse"},
        )

        with patch.object(attendance_app, "fetch_reports", return_value=[SAMPLE_ROW]):
            text = self.client.get("/admin/export.csv").get_data(as_text=True)

        rows = list(csv.reader(io.StringIO(text)))
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(rows[0]), len(rows[1]))
        self.assertEqual(rows[1][0], "Greater Accra Zone")
        self.assertEqual(rows[1][-1], "2")

    def test_export_neutralises_formula_like_text(self):
        self.client.post(
            "/admin/login",
            data={"username": "admin", "password": "correct-horse"},
        )
        hostile = dict(SAMPLE_ROW, zone="=1+1")

        with patch.object(attendance_app, "fetch_reports", return_value=[hostile]):
            text = self.client.get("/admin/export.csv").get_data(as_text=True)

        rows = list(csv.reader(io.StringIO(text)))
        self.assertEqual(rows[1][0], "'=1+1")

    def test_export_reports_database_failure(self):
        self.client.post(
            "/admin/login",
            data={"username": "admin", "password": "correct-horse"},
        )

        with patch.object(attendance_app, "fetch_reports", side_effect=RuntimeError("offline")):
            response = self.client.get("/admin/export.csv")

        self.assertEqual(response.status_code, 503)
        self.assertIn(b"Could not load reports", response.data)

    def test_export_does_not_include_campus_columns(self):
        self.client.post(
            "/admin/login",
            data={"username": "admin", "password": "correct-horse"},
        )

        with patch.object(attendance_app, "fetch_reports", return_value=[SAMPLE_ROW]):
            text = self.client.get("/admin/export.csv").get_data(as_text=True)

        rows = list(csv.reader(io.StringIO(text)))
        self.assertEqual(len(rows[0]), 20)
        self.assertNotIn("campus_male", rows[0])
        self.assertNotIn("campus_female", rows[0])

    def test_export_includes_split_worker_columns(self):
        self.client.post(
            "/admin/login",
            data={"username": "admin", "password": "correct-horse"},
        )

        with patch.object(attendance_app, "fetch_reports", return_value=[SAMPLE_ROW]):
            text = self.client.get("/admin/export.csv").get_data(as_text=True)

        rows = list(csv.reader(io.StringIO(text)))
        self.assertIn("workers_brothers", rows[0])
        self.assertIn("workers_sisters", rows[0])
        self.assertIn("workers_total", rows[0])
        self.assertEqual(rows[1][rows[0].index("workers_brothers")], "5")
        self.assertEqual(rows[1][rows[0].index("workers_sisters")], "3")
        self.assertEqual(rows[1][rows[0].index("workers_total")], "8")


class RepairDetectionTests(unittest.TestCase):
    def test_flags_locations_and_people_groups_only_when_missing(self):
        complete = dict(
            SAMPLE_ROW,
            total_locations=2,
            adults_male=1,
            adults_female=1,
            youths_male=1,
            youths_female=1,
            ypf_male=0,
            ypf_female=0,
        )
        missing = dict(
            SAMPLE_ROW,
            id=9,
            division="Missing div",
            total_locations=0,
            adults_male=0,
            adults_female=0,
            youths_male=0,
            youths_female=0,
            ypf_male=0,
            ypf_female=0,
        )

        result = attendance_app.find_reports_missing_data([complete, missing])

        self.assertEqual([row["id"] for row in result], [9])
        self.assertIn("Locations", result[0]["missing_labels"])
        self.assertIn("Adults/Youths/YPF", result[0]["missing_labels"])


class AdminPagesTests(unittest.TestCase):
    def setUp(self):
        self.client = attendance_app.app.test_client()
        self.env = patch.dict(os.environ, CREDENTIALS)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.latest = patch.object(
            attendance_app, "fetch_latest_report_id", return_value=0
        )
        self.latest.start()
        self.addCleanup(self.latest.stop)
        self.client.post(
            "/admin/login",
            data={"username": "admin", "password": "correct-horse"},
        )

    def test_reports_tab_shows_submitted_rows(self):
        with patch.object(attendance_app, "fetch_reports", return_value=[SAMPLE_ROW]):
            response = self.client.get("/admin")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Weija", response.data)
        self.assertIn(b"Reports", response.data)
        self.assertIn(b"Defaulters", response.data)

    def test_admin_page_exposes_live_update_hooks(self):
        with patch.object(
            attendance_app, "fetch_reports", return_value=[SAMPLE_ROW]
        ), patch.object(attendance_app, "fetch_latest_report_id", return_value=41):
            response = self.client.get("/admin")

        html = response.get_data(as_text=True)
        self.assertIn('data-latest-report-id="41"', html)
        self.assertIn('id="adminToasts"', html)
        self.assertIn("Summary", html)

    def test_reports_tab_surfaces_database_failure(self):
        with patch.object(attendance_app, "fetch_reports", side_effect=RuntimeError("offline")):
            response = self.client.get("/admin")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Could not load reports", response.data)

    def test_reports_table_has_mobile_labels(self):
        with patch.object(attendance_app, "fetch_reports", return_value=[SAMPLE_ROW]):
            response = self.client.get("/admin")

        html = response.get_data(as_text=True)
        for label in ("Zone", "Region", "Division", "Date", "In person", "Online", "Grand total", "Submitted", "Actions"):
            self.assertIn(f'data-label="{label}"', html)

    def test_report_dialog_has_printable_branding(self):
        with patch.object(attendance_app, "fetch_reports", return_value=[SAMPLE_ROW]):
            response = self.client.get("/admin")

        html = response.get_data(as_text=True)
        self.assertIn('id="printReportBtn"', html)
        self.assertIn('class="report-print-header"', html)
        self.assertIn('class="report-print-logo"', html)
        self.assertIn('src="/logo"', html)
        self.assertIn("Membership Report", html)

    def test_reports_tab_has_a_full_detail_dialog(self):
        with patch.object(attendance_app, "fetch_reports", return_value=[SAMPLE_ROW]):
            response = self.client.get("/admin")

        html = response.get_data(as_text=True)
        self.assertIn("admin-report-trigger", html)
        self.assertIn('id="reportDialog"', html)
        self.assertIn("data-report=", html)
        for label in (
            "Church locations",
            "Pastors",
            "Workers — Brothers",
            "Workers — Sisters",
            "Workers — Total",
            "Adults — Male",
            "Adults — Female",
            "Youths — Male",
            "Youths — Female",
            "YPF — Male",
            "YPF — Female",
            "Children — Boys",
            "Children — Girls",
            "Online — Male",
            "Online — Female",
        ):
            self.assertIn(label, html)

    def test_reports_tab_excludes_campus_from_totals(self):
        row = dict(SAMPLE_ROW, campus_male=100, campus_female=100)

        with patch.object(attendance_app, "fetch_reports", return_value=[row]):
            response = self.client.get("/admin")

        html = response.get_data(as_text=True)
        self.assertIn('<td class="numeric" data-label="In person">64</td>', html)
        self.assertIn('<td class="numeric total" data-label="Grand total">67</td>', html)
        self.assertNotIn("264", html)

    def test_summary_tab_renders_nested_totals(self):
        with patch.object(
            attendance_app, "fetch_reports_for_date", return_value=[SAMPLE_ROW]
        ):
            response = self.client.get("/admin?tab=summary")

        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Consolidated summary", html)
        self.assertIn("Greater Accra Zone", html)
        self.assertIn("Kasoa", html)
        self.assertIn("Weija", html)
        self.assertIn("W. Brothers", html)
        self.assertIn("Grand total", html)
        self.assertIn('id="printSummaryBtn"', html)
        self.assertIn('class="summary-print-header"', html)
        self.assertIn("Consolidated Membership Report", html)

    def test_breakdown_tab_renders_six_separate_tables(self):
        second = dict(
            SAMPLE_ROW,
            zone="Ashanti Zone A",
            region="Kumasi South",
            division="Kumasi South div",
            adults_male=10,
            adults_female=12,
        )
        with patch.object(
            attendance_app, "fetch_reports_for_date", return_value=[SAMPLE_ROW, second]
        ):
            response = self.client.get("/admin?tab=breakdown")

        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        for title in (
            "Zonal workforce &amp; locations",
            "Zonal membership",
            "Regional workforce &amp; locations",
            "Regional membership",
            "Divisional workforce &amp; locations",
            "Divisional membership",
        ):
            self.assertIn(title, html)
        self.assertIn("All zones", html)
        self.assertIn("All regions", html)
        self.assertIn("All divisions", html)
        self.assertIn("Kumasi South div", html)
        self.assertGreaterEqual(html.count('class="breakdown-table"'), 6)

        regional = html[html.index("Regional workforce") : html.index("Regional membership")]
        self.assertNotIn(">Zone</th>", regional)
        self.assertIn(">Region</th>", regional)

        divisional = html[html.index("Divisional workforce") : html.index("Divisional membership")]
        self.assertNotIn(">Zone</th>", divisional)
        self.assertNotIn(">Region</th>", divisional)
        self.assertIn(">Division</th>", divisional)

    def test_breakdown_tab_has_print_button_and_executive_header(self):
        with patch.object(
            attendance_app, "fetch_reports_for_date", return_value=[SAMPLE_ROW]
        ), patch.object(attendance_app, "fetch_latest_report_id", return_value=0):
            response = self.client.get("/admin?tab=breakdown")

        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('id="printBreakdownBtn"', html)
        self.assertIn("Print breakdown", html)
        self.assertIn("admin-breakdown-page", html)
        self.assertIn('class="summary-print-header breakdown-print-header"', html)
        self.assertIn("Executive Membership Breakdown", html)
        self.assertIn('class="summary-print-logo"', html)
        self.assertIn("breakdown-print-sections", html)
        self.assertIn('class="breakdown-print-table"', html)
        self.assertIn('class="breakdown-print-title-row"', html)
        self.assertIn('class="breakdown-print-column-row"', html)
        self.assertIn("Workforce &amp; locations", html)
        self.assertIn("Membership", html)
        breakdown_panel = html[html.index('breakdown-panel') :]
        self.assertNotIn('class="summary-table"', breakdown_panel)

    def test_campus_tab_lists_one_row_per_institution(self):
        campus_row = {
            "id": 5,
            "zone": "Greater Accra Zone",
            "region": "Accra Metro",
            "division": "Laterbiokorshie",
            "institution_name": "Korle Bu Teaching Hospital",
            "total_pastors": 16,
            "campus_brothers": 15,
            "campus_sisters": 23,
            "children_boys": 4,
            "children_girls": 5,
            "online_male": 0,
            "online_female": 0,
            "reporting_date": "2026-11-29",
            "submitted_at": "2026-11-29 09:42:26",
        }
        with patch.object(
            attendance_app, "fetch_campus_reports", return_value=[campus_row]
        ), patch.object(
            attendance_app, "fetch_latest_report_id", return_value=0
        ):
            response = self.client.get("/admin?tab=campus")

        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Campus fellowship", html)
        self.assertIn("Korle Bu Teaching Hospital", html)
        self.assertIn("Laterbiokorshie", html)
        self.assertIn("Campus Brothers", html)
        self.assertIn("Campus Sisters", html)
        self.assertIn("38", html)
        self.assertIn("Grand total", html)

    def test_campus_export_writes_csv_when_signed_in(self):
        campus_row = {
            "id": 5,
            "zone": "Greater Accra Zone",
            "region": "Accra Metro",
            "division": "Laterbiokorshie",
            "institution_name": "Korle Bu Teaching Hospital",
            "total_pastors": 16,
            "campus_brothers": 15,
            "campus_sisters": 23,
            "children_boys": 4,
            "children_girls": 5,
            "online_male": 0,
            "online_female": 0,
            "reporting_date": "2026-11-29",
            "submitted_at": "2026-11-29 09:42:26",
        }
        self.client.post(
            "/admin/login",
            data={"username": "admin", "password": "correct-horse"},
        )

        with patch.object(
            attendance_app, "fetch_campus_reports", return_value=[campus_row]
        ):
            response = self.client.get("/admin/export.csv?tab=campus")

        self.assertEqual(response.status_code, 200)
        self.assertIn("text/csv", response.content_type)
        text = response.get_data(as_text=True)
        self.assertIn("institution_name", text)
        self.assertIn("Korle Bu Teaching Hospital", text)
        self.assertIn("campus_brothers", text)

    def test_campus_tab_reports_database_failure(self):
        with patch.object(
            attendance_app, "fetch_campus_reports", side_effect=RuntimeError("offline")
        ), patch.object(
            attendance_app, "fetch_latest_report_id", return_value=0
        ):
            response = self.client.get("/admin?tab=campus")

        self.assertEqual(response.status_code, 200)
        self.assertIn("Could not load campus reports", response.get_data(as_text=True))

    def test_duplicates_tab_lists_duplicate_divisions(self):
        second = dict(SAMPLE_ROW, id=8, submitted_at="2026-11-26 19:00:00")
        with patch.object(
            attendance_app, "fetch_reports_for_date", return_value=[SAMPLE_ROW, second]
        ):
            response = self.client.get("/admin?tab=duplicates")

        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Duplicate divisions", html)
        self.assertIn("Weija", html)
        self.assertIn("2 in division", html)
        self.assertIn("2026-11-26 18:00:00", html)
        self.assertIn("2026-11-26 19:00:00", html)
        self.assertIn("delete-trigger", html)
        self.assertGreaterEqual(html.count("delete-trigger"), 2)
        self.assertIn('id="deleteTarget"', html)

    def test_repair_tab_lists_only_reports_with_missing_data(self):
        missing = dict(
            SAMPLE_ROW,
            id=9,
            division="Missing div",
            total_locations=0,
            adults_male=0,
            adults_female=0,
            youths_male=0,
            youths_female=0,
            ypf_male=0,
            ypf_female=0,
        )
        with patch.object(
            attendance_app, "fetch_reports_for_date", return_value=[SAMPLE_ROW, missing]
        ):
            response = self.client.get("/admin?tab=repair")

        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Missing data repair", html)
        self.assertIn("Missing div", html)
        self.assertNotIn("Weija</strong>", html)
        self.assertIn("/admin/reports/9/edit", html)
        self.assertIn("Locations", html)
        self.assertIn("Adults/Youths/YPF", html)

    def test_edit_report_form_renders_existing_values(self):
        with patch.object(attendance_app, "fetch_report_by_id", return_value=SAMPLE_ROW):
            response = self.client.get("/admin/reports/7/edit")

        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Edit report data", html)
        self.assertIn("Weija", html)
        self.assertIn('value="20"', html)
        self.assertIn('name="csrf_token"', html)

    def test_edit_report_updates_values_and_derives_total_workers(self):
        statements = []

        class Cursor:
            def execute(self, sql, params=None):
                statements.append((" ".join(str(sql).split()), params))

            def close(self):
                pass

        class Connection:
            def cursor(self, dictionary=False):
                return Cursor()

            def commit(self):
                pass

            def close(self):
                pass

        with self.client.session_transaction() as session:
            session["csrf_token"] = "edit-token"

        payload = {field: "1" for field in attendance_app.INTEGER_FIELDS}
        payload.update(
            {
                "csrf_token": "edit-token",
                "zone": SAMPLE_ROW["zone"],
                "region": SAMPLE_ROW["region"],
                "division": SAMPLE_ROW["division"],
                "workers_brothers": "4",
                "workers_sisters": "3",
            }
        )

        with patch.object(
            attendance_app, "fetch_report_by_id", return_value=SAMPLE_ROW
        ), patch.object(attendance_app, "get_connection", return_value=Connection()):
            response = self.client.post("/admin/reports/7/edit", data=payload)

        self.assertEqual(response.status_code, 302)
        self.assertIn("tab=repair", response.headers["Location"])
        self.assertEqual(len(statements), 1)
        sql, params = statements[0]
        self.assertTrue(sql.startswith("UPDATE attendance_reports SET"))
        self.assertIn("total_workers=%s", sql)
        self.assertIn(7, params)
        self.assertEqual(params[-1], 7)

    def test_totals_tab_renders_grouped_kpi_cards(self):
        with patch.object(
            attendance_app, "fetch_reports_for_date", return_value=[SAMPLE_ROW]
        ):
            response = self.client.get("/admin?tab=totals")

        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Grand totals", html)
        self.assertIn("Workforce &amp; locations", html)
        self.assertIn("Adults", html)
        self.assertIn("Youths", html)
        self.assertIn("YPF", html)
        self.assertIn("Children", html)
        self.assertIn("Online attendees", html)
        for label in (
            "Church locations",
            "Pastors",
            "Workers — Brothers",
            "Workers — Sisters",
            "Adults — Male",
            "Adults — Female",
            "Youths — Male",
            "Youths — Female",
            "YPF — Male",
            "YPF — Female",
            "Children — Boys",
            "Children — Girls",
            "Online — Male",
            "Online — Female",
        ):
            self.assertIn(label, html)
        self.assertEqual(html.count('class="total-card '), 14)
        self.assertIn(">20<", html)
        self.assertIn(">22<", html)

    def test_summary_tab_uses_the_reporting_date(self):
        with patch.object(
            attendance_app, "fetch_reports_for_date", return_value=[]
        ) as fetch:
            self.client.get("/admin?tab=summary")

        fetch.assert_called_once_with("2026-11-29")

    def test_defaulters_tab_walks_the_whole_hierarchy(self):
        with patch.object(attendance_app, "fetch_submitted_pairs", return_value=[]):
            response = self.client.get("/admin?tab=defaulters")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Tarkwa div", response.data)
        self.assertIn(b"Sunday, 29 November 2026", response.data)

    def test_defaulters_tab_surfaces_database_failure(self):
        with patch.object(
            attendance_app, "fetch_submitted_pairs", side_effect=RuntimeError("offline")
        ):
            response = self.client.get("/admin?tab=defaulters")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Could not load reports", response.data)

    def test_defaulters_tab_uses_the_current_reporting_date(self):
        with patch.object(attendance_app, "fetch_submitted_pairs", return_value=[]) as fetch:
            self.client.get("/admin?tab=defaulters")

        fetch.assert_called_once_with("2026-11-29")

    def test_search_term_is_passed_to_the_query(self):
        with patch.object(attendance_app, "fetch_reports", return_value=[]) as fetch:
            self.client.get("/admin?q=Kasoa")

        fetch.assert_called_once_with("Kasoa")

    def test_like_wildcards_are_escaped(self):
        class Cursor:
            def execute(self, sql, params):
                self.sql = sql
                self.params = params

            def fetchall(self):
                return []

            def close(self):
                pass

        cursor = Cursor()

        class Connection:
            def cursor(self, dictionary=False):
                return cursor

            def close(self):
                pass

        with patch.object(attendance_app, "get_connection", return_value=Connection()):
            attendance_app.fetch_reports("100%_")

        self.assertIn("ESCAPE '!'", cursor.sql)
        self.assertEqual(cursor.params, ("%100!%!_%",) * 3)


class AdminDeleteTests(unittest.TestCase):
    def setUp(self):
        self.client = attendance_app.app.test_client()
        self.env = patch.dict(os.environ, CREDENTIALS)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.latest = patch.object(
            attendance_app, "fetch_latest_report_id", return_value=0
        )
        self.latest.start()
        self.addCleanup(self.latest.stop)
        self.client.post(
            "/admin/login",
            data={"username": "admin", "password": "correct-horse"},
        )

    def csrf_token(self):
        with patch.object(attendance_app, "fetch_reports", return_value=[SAMPLE_ROW]):
            html = self.client.get("/admin").get_data(as_text=True)
        match = re.search(r'name="csrf_token" value="([^"]+)"', html)
        self.assertIsNotNone(match, "Reports page must include a CSRF token")
        return match.group(1)

    def delete_connection(self, calls):
        class Cursor:
            def execute(self, sql, params):
                calls.append((" ".join(sql.split()), params))

            def close(self):
                pass

        class Connection:
            def cursor(self, dictionary=False):
                return Cursor()

            def commit(self):
                pass

            def close(self):
                pass

        return Connection()

    def test_signed_out_admin_cannot_delete(self):
        self.client.post("/admin/logout")
        calls = []

        with patch.object(
            attendance_app, "get_connection", return_value=self.delete_connection(calls)
        ):
            response = self.client.post("/admin/reports/7/delete")

        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login", response.headers["Location"])
        self.assertEqual(calls, [])

    def test_reports_page_offers_a_styled_delete_dialog_for_each_row(self):
        with patch.object(attendance_app, "fetch_reports", return_value=[SAMPLE_ROW]):
            html = self.client.get("/admin").get_data(as_text=True)

        self.assertIn('<dialog id="deleteDialog" class="admin-dialog"', html)
        self.assertIn('data-delete-action="/admin/reports/7/delete"', html)
        self.assertIn('data-delete-label="Weija"', html)
        self.assertIn('id="confirmDeleteBtn"', html)
        self.assertIn('name="csrf_token"', html)
        self.assertIn('name="q"', html)
        self.assertIn("/static/admin.js", html)

    def test_delete_removes_the_selected_report_and_keeps_search(self):
        token = self.csrf_token()
        calls = []

        with patch.object(
            attendance_app, "get_connection", return_value=self.delete_connection(calls)
        ), patch.object(attendance_app, "fetch_reports", return_value=[]):
            response = self.client.post(
                "/admin/reports/7/delete",
                data={"csrf_token": token, "q": "Kasoa"},
            )

        self.assertEqual(response.status_code, 302)
        self.assertIn("q=Kasoa", response.headers["Location"])
        self.assertIn("deleted=1", response.headers["Location"])
        self.assertEqual(
            calls, [("DELETE FROM attendance_reports WHERE id = %s", (7,))]
        )
        follow_up = self.client.get(response.headers["Location"])
        self.assertIn(b"Report deleted.", follow_up.data)

    def test_delete_can_return_to_the_duplicates_tab(self):
        token = self.csrf_token()
        calls = []

        with patch.object(
            attendance_app, "get_connection", return_value=self.delete_connection(calls)
        ):
            response = self.client.post(
                "/admin/reports/7/delete",
                data={"csrf_token": token, "q": "", "tab": "duplicates"},
            )

        self.assertEqual(response.status_code, 302)
        self.assertIn("tab=duplicates", response.headers["Location"])

    def test_delete_rejects_an_invalid_csrf_token(self):
        self.csrf_token()
        calls = []

        with patch.object(
            attendance_app, "get_connection", return_value=self.delete_connection(calls)
        ):
            response = self.client.post(
                "/admin/reports/7/delete",
                data={"csrf_token": "not-the-session-token", "q": "Kasoa"},
            )

        self.assertEqual(response.status_code, 400)
        self.assertIn(b"Invalid form token", response.data)
        self.assertEqual(calls, [])

    def test_delete_surfaces_database_failure(self):
        token = self.csrf_token()

        with patch.object(attendance_app, "get_connection", side_effect=RuntimeError("offline")):
            response = self.client.post(
                "/admin/reports/7/delete", data={"csrf_token": token}
            )

        self.assertEqual(response.status_code, 503)
        self.assertIn(b"Could not delete report", response.data)


class FormEntryPointTests(unittest.TestCase):
    def test_form_footer_links_to_admin_login(self):
        html = attendance_app.app.test_client().get("/").get_data(as_text=True)

        self.assertIn('href="/admin/login"', html)
        self.assertIn("Admin", html)


if __name__ == "__main__":
    unittest.main()
