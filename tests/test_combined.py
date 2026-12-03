import unittest

import app as attendance_app


MAIN_ROW = {
    "id": 7,
    "zone": "Greater Accra Zone",
    "region": "Kasoa",
    "division": "Weija",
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
    "children_boys": 6,
    "children_girls": 7,
    "online_male": 1,
    "online_female": 2,
}

CAMPUS_ROW = {
    "id": 5,
    "zone": "Greater Accra Zone",
    "region": "Kasoa",
    "division": "Weija",
    "institution_name": "Regent University Campus",
    "total_pastors": 2,
    "campus_brothers": 4,
    "campus_sisters": 5,
    "workers_brothers": 1,
    "workers_sisters": 1,
    "children_boys": 3,
    "children_girls": 2,
    "online_male": 1,
    "online_female": 0,
}


class CombinedAggregationTests(unittest.TestCase):
    def test_campus_totals_group_by_zone_region_division(self):
        result = attendance_app.aggregate_campus_reports([CAMPUS_ROW])

        self.assertEqual(result["campus_count"], 1)
        self.assertEqual(result["zone_count"], 1)
        self.assertEqual(result["region_count"], 1)
        self.assertEqual(result["division_count"], 1)
        overall = result["overall"]
        self.assertEqual(overall["institutions"], 1)
        self.assertEqual(overall["total_pastors"], 2)
        self.assertEqual(overall["campus_brothers"], 4)
        self.assertEqual(overall["campus_sisters"], 5)
        self.assertEqual(overall["total_campus"], 9)
        self.assertEqual(overall["grand_total"], 15)
        division = result["zones"][0]["regions"][0]["divisions"][0]
        self.assertEqual(division["totals"]["grand_total"], 15)

    def test_combined_merges_shared_metrics_and_grand_total(self):
        result = attendance_app.aggregate_combined_reports([MAIN_ROW], [CAMPUS_ROW])

        totals = result["overall"]
        self.assertEqual(totals["reports"], 1)
        self.assertEqual(totals["total_locations"], 2)
        self.assertEqual(totals["total_pastors"], 5)
        self.assertEqual(totals["workers_brothers"], 9)
        self.assertEqual(totals["workers_sisters"], 8)
        self.assertEqual(totals["total_workers"], 17)
        self.assertEqual(totals["adults_male"], 20)
        self.assertEqual(totals["youths_female"], 5)
        self.assertEqual(totals["ypf_male"], 0)
        self.assertEqual(totals["children_boys"], 9)
        self.assertEqual(totals["children_girls"], 9)
        self.assertEqual(totals["online_male"], 2)
        self.assertEqual(totals["online_female"], 2)
        self.assertEqual(totals["in_person"], 78)
        self.assertEqual(totals["online_total"], 4)
        self.assertEqual(totals["grand_total"], 82)

    def test_combined_exposes_campus_gender_totals_at_every_level(self):
        result = attendance_app.aggregate_combined_reports([MAIN_ROW], [CAMPUS_ROW])

        for totals in (
            result["overall"],
            result["zones"][0]["totals"],
            result["zones"][0]["regions"][0]["totals"],
            result["zones"][0]["regions"][0]["divisions"][0]["totals"],
        ):
            self.assertEqual(totals["campus_male"], 4)
            self.assertEqual(totals["campus_female"], 5)
            self.assertEqual(totals["children_boys"], 9)
            self.assertEqual(totals["online_male"], 2)

    def test_combined_merges_walewale_campus_into_nalerigu_div(self):
        main_nalerigu = dict(
            MAIN_ROW,
            id=76,
            zone="Northern Zone",
            region="Nalerigu",
            division="Nalerigu div",
        )
        campus_walewale = dict(
            CAMPUS_ROW,
            id=56,
            zone="Northern Zone",
            region="Nalerigu",
            division="Walewale",
            institution_name="Deeper Life Bible Church Walewale",
            total_pastors=4,
            campus_brothers=0,
            campus_sisters=0,
            children_boys=15,
            children_girls=7,
            online_male=0,
            online_female=0,
        )

        result = attendance_app.aggregate_combined_reports(
            [main_nalerigu], [campus_walewale]
        )

        self.assertEqual(result["zone_count"], 1)
        self.assertEqual(result["division_count"], 1)
        divisions = [
            division
            for zone in result["zones"]
            for region in zone["regions"]
            for division in region["divisions"]
        ]
        self.assertEqual([d["name"] for d in divisions], ["Nalerigu div"])
        totals = divisions[0]["totals"]
        self.assertEqual(totals["total_pastors"], 7)
        self.assertEqual(totals["children_boys"], 21)
        self.assertEqual(totals["children_girls"], 14)
        self.assertEqual(totals["grand_total"], 89)

    def test_combined_includes_campus_only_divisions(self):
        campus_only = dict(
            CAMPUS_ROW,
            zone="Northern Zone",
            region="Tamale",
            division="Savelugu",
            institution_name="Savelugu Nursing College",
        )
        result = attendance_app.aggregate_combined_reports([MAIN_ROW], [campus_only])

        self.assertEqual(result["zone_count"], 2)
        self.assertEqual(result["report_count"], 1)
        self.assertEqual(result["overall"]["grand_total"], 82)
        zone = next(z for z in result["zones"] if z["name"] == "Northern Zone")
        self.assertEqual(zone["totals"]["grand_total"], 15)

    def test_combined_handles_empty_inputs(self):
        result = attendance_app.aggregate_combined_reports([], [])

        self.assertEqual(result["overall"]["grand_total"], 0)
        self.assertEqual(result["zones"], [])


if __name__ == "__main__":
    unittest.main()
