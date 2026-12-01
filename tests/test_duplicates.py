import unittest

import app as attendance_app


def row(report_id, zone, region, division, submitted_at):
    return {
        "id": report_id,
        "zone": zone,
        "region": region,
        "division": division,
        "submitted_at": submitted_at,
    }


class DuplicateDivisionTests(unittest.TestCase):
    def test_flags_only_divisions_with_more_than_one_submission(self):
        rows = [
            row(1, "Zone A", "Region 1", "Division 1", "2026-11-29 10:00:00"),
            row(2, "Zone A", "Region 1", "Division 2", "2026-11-29 10:30:00"),
            row(3, "Zone A", "Region 1", "Division 1", "2026-11-29 12:00:00"),
            row(4, "Zone B", "Region 2", "Division 3", "2026-11-29 09:00:00"),
            row(5, "Zone B", "Region 2", "Division 3", "2026-11-29 11:00:00"),
        ]

        duplicates = attendance_app.find_duplicate_divisions(rows)

        self.assertEqual(len(duplicates), 2)
        first = duplicates[0]
        self.assertEqual(first["division"], "Division 1")
        self.assertEqual(first["count"], 2)
        self.assertEqual(first["report_ids"], [1, 3])
        self.assertEqual(first["first_submitted"], "2026-11-29 10:00:00")
        self.assertEqual(first["last_submitted"], "2026-11-29 12:00:00")

        second = duplicates[1]
        self.assertEqual(second["division"], "Division 3")
        self.assertEqual(second["count"], 2)
        self.assertEqual(second["report_ids"], [4, 5])
        self.assertEqual(second["first_submitted"], "2026-11-29 09:00:00")
        self.assertEqual(second["last_submitted"], "2026-11-29 11:00:00")

    def test_returns_every_report_entry_in_duplicate_divisions(self):
        rows = [
            row(1, "Zone A", "Region 1", "Division 1", "2026-11-29 10:00:00"),
            row(2, "Zone A", "Region 1", "Division 2", "2026-11-29 10:30:00"),
            row(3, "Zone A", "Region 1", "Division 1", "2026-11-29 12:00:00"),
            row(4, "Zone B", "Region 2", "Division 3", "2026-11-29 09:00:00"),
            row(5, "Zone B", "Region 2", "Division 3", "2026-11-29 11:00:00"),
        ]

        entries = attendance_app.find_duplicate_reports(rows)

        self.assertEqual([item["id"] for item in entries], [1, 3, 4, 5])
        self.assertEqual([item["duplicate_count"] for item in entries], [2, 2, 2, 2])

    def test_returns_empty_when_every_division_is_unique(self):
        rows = [
            row(1, "Zone A", "Region 1", "Division 1", "2026-11-29 10:00:00"),
            row(2, "Zone A", "Region 1", "Division 2", "2026-11-29 11:00:00"),
        ]

        self.assertEqual(attendance_app.find_duplicate_divisions(rows), [])


if __name__ == "__main__":
    unittest.main()
