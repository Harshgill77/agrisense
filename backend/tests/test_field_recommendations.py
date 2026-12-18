import unittest
from datetime import date

from app.services.analysis.field_recommendation_service import build_field_recommendations


def ids(steps):
    return [s["id"] for s in steps]


class FieldRecommendationTests(unittest.TestCase):
    def test_always_three_or_four_numbered_steps(self):
        for crop, stage, level in [("Paddy", "Tillering", "No Stress"), ("Wheat", "Vegetative", "Low Stress"),
                                   ("Cotton", "Flowering", "High Stress"), ("Bare Soil", "Fallow / Bare", "High Stress"),
                                   ("Unknown", "Unknown", "Insufficient Data")]:
            steps = build_field_recommendations(crop=crop, growth_stage=stage, stress_level=level, stress_score=50,
                                                indicators={"ndvi": 0.5}, today=date(2026, 8, 1))
            self.assertTrue(3 <= len(steps) <= 4, (crop, ids(steps)))
            self.assertEqual([s["step"] for s in steps], list(range(1, len(steps) + 1)))
            for s in steps:
                self.assertTrue(s["title"] and s["detail"] and s["why"])

    def test_harvested_paddy_in_november(self):
        steps = build_field_recommendations(crop="Paddy", growth_stage="Harvest", stress_level="High Stress",
                                            stress_score=66, indicators={"ndvi": 0.21, "ndmi": -0.12},
                                            district="Barnala", today=date(2026, 11, 20))
        self.assertEqual(ids(steps)[:2], ["no_burning", "sow_wheat"])
        self.assertIn("late-sown", steps[1]["title"])
        self.assertIn("ignore_stress", ids(steps))          # bare soil, not a thirsty crop
        self.assertNotIn("irrigate_now", ids(steps))

    def test_timely_wheat_window_before_15_november(self):
        steps = build_field_recommendations(crop="Paddy", growth_stage="Harvest", stress_level="Low Stress",
                                            stress_score=20, indicators={"ndvi": 0.2}, today=date(2026, 11, 5))
        self.assertIn("before mid-November", next(s for s in steps if s["id"] == "sow_wheat")["title"])

    def test_growing_crop_under_high_stress_gets_irrigation_first(self):
        steps = build_field_recommendations(crop="Cotton", growth_stage="Flowering", stress_level="Severe Stress",
                                            stress_score=85, indicators={"ndvi": 0.7, "ndmi": 0.02},
                                            district="Fazilka", today=date(2026, 8, 20))
        self.assertEqual(steps[0]["id"], "irrigate_now")
        self.assertIn("scout_cotton", ids(steps))

    def test_yellow_rust_only_in_submountain_districts(self):
        common = dict(crop="Wheat", growth_stage="Vegetative", stress_level="Low Stress", stress_score=20,
                      indicators={"ndvi": 0.6}, today=date(2027, 1, 15))
        self.assertIn("yellow_rust", ids(build_field_recommendations(district="Gurdaspur", **common)))
        self.assertNotIn("yellow_rust", ids(build_field_recommendations(district="Bathinda", **common)))

    def test_uncertain_crop_asks_for_confirmation(self):
        steps = build_field_recommendations(crop="Paddy", growth_stage="Tillering", stress_level="Low Stress",
                                            stress_score=20, indicators={"ndvi": 0.5}, crop_confidence=0.37,
                                            prior_only=True, today=date(2026, 8, 1))
        self.assertIn("confirm_crop", ids(steps))


if __name__ == "__main__":
    unittest.main()
