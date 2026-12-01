import unittest
from unittest.mock import patch

import app as attendance_app


class MigrationTests(unittest.TestCase):
    def test_init_db_adds_missing_required_columns(self):
        statements = []

        class Cursor:
            def __init__(self):
                self.rows = []
                self.single = (0,)

            def execute(self, sql, params=None):
                statements.append(" ".join(str(sql).split()))
                if "information_schema.COLUMNS" in str(sql):
                    self.rows = [
                        ("id",),
                        ("zone",),
                        ("region",),
                        ("division",),
                        ("total_pastors",),
                        ("children_boys",),
                        ("children_girls",),
                        ("online_male",),
                        ("online_female",),
                        ("reporting_date",),
                        ("submitted_at",),
                        ("workers_brothers",),
                        ("workers_sisters",),
                    ]

            def fetchall(self):
                return self.rows

            def fetchone(self):
                return self.single

            def close(self):
                pass

        cursor = Cursor()

        class Connection:
            def cursor(self):
                return cursor

            def commit(self):
                pass

            def close(self):
                pass

        with patch.object(
            attendance_app, "get_connection", return_value=Connection()
        ), patch.object(attendance_app, "DB_CONFIG", {"database": "souls"}):
            attendance_app.init_db()

        sql = "\n".join(statements)
        for column in (
            "total_locations",
            "total_workers",
            "adults_male",
            "adults_female",
            "youths_male",
            "youths_female",
            "ypf_male",
            "ypf_female",
            "campus_male",
            "campus_female",
        ):
            self.assertIn(f"ADD COLUMN {column} ", sql)
        self.assertNotIn("ADD COLUMN total_pastors ", sql)
        self.assertNotIn("ADD COLUMN workers_brothers ", sql)

    def test_init_db_adds_unique_division_index(self):
        statements = []
        single_values = []

        class Cursor:
            def __init__(self):
                self.rows = []

            def execute(self, sql, params=None):
                statements.append(" ".join(str(sql).split()))
                if "information_schema.COLUMNS" in str(sql):
                    self.rows = [
                        ("id",),
                        ("zone",),
                        ("region",),
                        ("division",),
                        ("reporting_date",),
                        ("submitted_at",),
                    ]
                elif "GROUP BY reporting_date" in str(sql):
                    single_values.append((0,))
                else:
                    single_values.append((0,))

            def fetchall(self):
                return self.rows

            def fetchone(self):
                return single_values[-1]

            def close(self):
                pass

        cursor = Cursor()

        class Connection:
            def cursor(self):
                return cursor

            def commit(self):
                pass

            def close(self):
                pass

        with patch.object(
            attendance_app, "get_connection", return_value=Connection()
        ), patch.object(attendance_app, "DB_CONFIG", {"database": "souls"}):
            attendance_app.init_db()

        sql = "\n".join(statements)
        self.assertIn("ADD UNIQUE KEY", sql)
        self.assertIn("(reporting_date, zone, region, division)", sql)


if __name__ == "__main__":
    unittest.main()
