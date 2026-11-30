import unittest

import app as attendance_app


def make_row(zone, region, division, **values):
    row = {
        "zone": zone,
        "region": region,
        "division": division,
        "total_locations": 0,
        "total_pastors": 0,
        "workers_brothers": 0,
        "workers_sisters": 0,
        "total_workers": 0,
        "adults_male": 0,
        "adults_female": 0,
        "youths_male": 0,
        "youths_female": 0,
        "ypf_male": 0,
        "ypf_female": 0,
        "children_boys": 0,
        "children_girls": 0,
        "online_male": 0,
        "online_female": 0,
    }
    row.update(values)
    return row


class SummaryAggregationTests(unittest.TestCase):
    def setUp(self):
        self.rows = [
            make_row(
                "Zone A",
                "Region A1",
                "Division A1",
                total_locations=1,
                total_pastors=2,
                workers_brothers=3,
                workers_sisters=4,
                total_workers=7,
                adults_male=10,
                adults_female=20,
                youths_male=1,
                youths_female=2,
                children_boys=3,
                children_girls=4,
                online_male=5,
                online_female=6,
            ),
            make_row(
                "Zone A",
                "Region A1",
                "Division A2",
                total_locations=2,
                total_pastors=1,
                workers_brothers=1,
                workers_sisters=1,
                total_workers=2,
                adults_male=1,
                adults_female=1,
                youths_male=1,
                youths_female=1,
                ypf_male=1,
                ypf_female=1,
                children_boys=1,
                children_girls=1,
                online_male=1,
                online_female=1,
            ),
            make_row(
                "Zone B",
                "Region B1",
                "Division B1",
                total_locations=3,
                adults_male=5,
                online_female=2,
            ),
        ]

    def test_overall_totals_are_hand_derived(self):
        summary = attendance_app.aggregate_reports(self.rows)
        overall = summary["overall"]

        self.assertEqual(summary["report_count"], 3)
        self.assertEqual(summary["zone_count"], 2)
        self.assertEqual(summary["region_count"], 2)
        self.assertEqual(summary["division_count"], 3)
        self.assertEqual(overall["reports"], 3)
        self.assertEqual(overall["total_locations"], 6)
        self.assertEqual(overall["total_pastors"], 3)
        self.assertEqual(overall["workers_brothers"], 4)
        self.assertEqual(overall["workers_sisters"], 5)
        self.assertEqual(overall["total_workers"], 9)
        self.assertEqual(overall["adults_male"], 16)
        self.assertEqual(overall["adults_female"], 21)
        self.assertEqual(overall["youths_male"], 2)
        self.assertEqual(overall["youths_female"], 3)
        self.assertEqual(overall["ypf_male"], 1)
        self.assertEqual(overall["ypf_female"], 1)
        self.assertEqual(overall["children_boys"], 4)
        self.assertEqual(overall["children_girls"], 5)
        self.assertEqual(overall["online_male"], 6)
        self.assertEqual(overall["online_female"], 9)
        self.assertEqual(overall["in_person"], 53)
        self.assertEqual(overall["online_total"], 15)
        self.assertEqual(overall["grand_total"], 68)

    def test_zone_region_division_hierarchy_is_aggregated(self):
        summary = attendance_app.aggregate_reports(self.rows)

        zone_a = summary["zones"][0]
        self.assertEqual(zone_a["name"], "Zone A")
        self.assertEqual(zone_a["totals"]["reports"], 2)
        self.assertEqual(zone_a["totals"]["total_locations"], 3)
        self.assertEqual(zone_a["totals"]["in_person"], 48)
        self.assertEqual(zone_a["totals"]["online_total"], 13)
        self.assertEqual(zone_a["totals"]["grand_total"], 61)
        self.assertEqual(len(zone_a["regions"]), 1)

        region = zone_a["regions"][0]
        self.assertEqual(region["name"], "Region A1")
        self.assertEqual(region["totals"], zone_a["totals"])
        self.assertEqual(
            [division["name"] for division in region["divisions"]],
            ["Division A1", "Division A2"],
        )
        self.assertEqual(region["divisions"][0]["totals"]["in_person"], 40)
        self.assertEqual(region["divisions"][0]["totals"]["online_total"], 11)
        self.assertEqual(region["divisions"][0]["totals"]["grand_total"], 51)
        self.assertEqual(region["divisions"][1]["totals"]["in_person"], 8)
        self.assertEqual(region["divisions"][1]["totals"]["online_total"], 2)
        self.assertEqual(region["divisions"][1]["totals"]["grand_total"], 10)

        zone_b = summary["zones"][1]
        self.assertEqual(zone_b["name"], "Zone B")
        self.assertEqual(zone_b["totals"]["reports"], 1)
        self.assertEqual(zone_b["totals"]["in_person"], 5)
        self.assertEqual(zone_b["totals"]["online_total"], 2)
        self.assertEqual(zone_b["totals"]["grand_total"], 7)


if __name__ == "__main__":
    unittest.main()
