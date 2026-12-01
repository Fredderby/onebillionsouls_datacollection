import unittest
from unittest.mock import patch

import mysql.connector

import app as attendance_app


def valid_payload():
    payload = {
        "zone": "Greater Accra Zone",
        "region": "Kasoa",
        "division": "Weija",
    }
    payload.update({field: "1" for field in attendance_app.INTEGER_FIELDS})
    return payload


class DuplicateSubmissionTests(unittest.TestCase):
    def setUp(self):
        self.client = attendance_app.app.test_client()

    def test_duplicate_submission_is_rejected_before_insert(self):
        statements = []

        class Cursor:
            def execute(self, sql, params=None):
                statements.append((" ".join(str(sql).split()), params))

            def fetchone(self):
                return (42,)

            def close(self):
                pass

        class Connection:
            def cursor(self):
                return Cursor()

            def commit(self):
                raise AssertionError("duplicate submission must not be committed")

            def rollback(self):
                pass

            def close(self):
                pass

        with patch.object(
            attendance_app, "get_connection", return_value=Connection()
        ):
            response = self.client.post("/submit", json=valid_payload())

        body = response.get_json()
        self.assertEqual(response.status_code, 409)
        self.assertFalse(body["ok"])
        self.assertIn("already submitted", body["message"])
        self.assertTrue(
            any(
                sql.startswith("SELECT id FROM attendance_reports")
                for sql, _ in statements
            )
        )
        self.assertFalse(
            any(
                sql.startswith("INSERT INTO attendance_reports")
                for sql, _ in statements
            )
        )

    def test_unique_constraint_violation_is_reported_as_a_duplicate(self):
        class Cursor:
            def execute(self, sql, params=None):
                if sql.strip().upper().startswith("INSERT"):
                    raise mysql.connector.errors.IntegrityError(
                        errno=1062, msg="Duplicate entry", sqlstate="23000"
                    )

            def fetchone(self):
                return None

            def close(self):
                pass

        class Connection:
            def __init__(self):
                self.rolled_back = False

            def cursor(self):
                return Cursor()

            def commit(self):
                raise AssertionError("duplicate submission must not be committed")

            def rollback(self):
                self.rolled_back = True

            def close(self):
                pass

        connection = Connection()
        with patch.object(
            attendance_app, "get_connection", return_value=connection
        ):
            response = self.client.post("/submit", json=valid_payload())

        body = response.get_json()
        self.assertEqual(response.status_code, 409)
        self.assertFalse(body["ok"])
        self.assertIn("already submitted", body["message"])
        self.assertTrue(connection.rolled_back)

    def test_first_submission_is_still_accepted(self):
        statements = []

        class Cursor:
            @property
            def lastrowid(self):
                return 77

            def execute(self, sql, params=None):
                statements.append((" ".join(str(sql).split()), params))

            def fetchone(self):
                return None

            def close(self):
                pass

        class Connection:
            def __init__(self):
                self.committed = False

            def cursor(self):
                return Cursor()

            def commit(self):
                self.committed = True

            def rollback(self):
                pass

            def close(self):
                pass

        connection = Connection()
        with patch.object(
            attendance_app, "get_connection", return_value=connection
        ):
            response = self.client.post("/submit", json=valid_payload())

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json(), {"ok": True, "id": 77})
        self.assertTrue(connection.committed)
        self.assertTrue(
            any(
                sql.startswith("INSERT INTO attendance_reports")
                for sql, _ in statements
            )
        )


if __name__ == "__main__":
    unittest.main()
