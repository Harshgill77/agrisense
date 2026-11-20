import unittest

from app.services.analysis.crop_analysis_service import _fuse_crop_signals, _vote_shares
from app.services.analysis.district_crop_prior_service import DistrictCropPriorService, infer_season
from app.services.crop.crop_name_utils import normalize_crop_name

# Known-good test field between Sangrur and Barnala (see CLAUDE.md); falls inside Barnala.
TEST_FIELD = {
    "type": "Polygon",
    "coordinates": [[[75.650, 30.2450], [75.652, 30.2450], [75.652, 30.2468], [75.650, 30.2468], [75.650, 30.2450]]],
}


class CropFusionTests(unittest.TestCase):
    def test_normalize_paddy_rice_alias(self):
        self.assertEqual(normalize_crop_name("Paddy/Rice"), "Paddy")

    def test_fuse_prefers_agreement_between_sources(self):
        phenology = {"label": "Paddy", "confidence": 0.8, "source": "satellite_phenology"}
        prior = {"label": "Paddy", "confidence": 0.9, "source": "district_crop_prior",
                 "distribution": {"Paddy": 0.9, "Cotton": 0.1}}
        gee_signal = {"label": "Wheat", "confidence": 0.6, "source": "gee_rf"}
        label, confidence, sources = _fuse_crop_signals(phenology, prior, gee_signal)
        self.assertEqual(label, "Paddy")
        self.assertGreater(confidence, 0.5)
        self.assertEqual(len(sources), 3)

    def test_phenology_label_outweighs_district_prior(self):
        # A cotton signature in a 98%-paddy district must still come out as Cotton.
        phenology = {"label": "Cotton", "confidence": 0.80, "source": "satellite_phenology"}
        prior = {"label": "Paddy", "confidence": 0.98, "source": "district_crop_prior",
                 "distribution": {"Paddy": 0.98, "Cotton": 0.02}}
        label, _, _ = _fuse_crop_signals(phenology, prior)
        self.assertEqual(label, "Cotton")

    def test_prior_spreads_weight_by_share(self):
        prior = {"label": "Paddy", "confidence": 0.6, "source": "district_crop_prior",
                 "distribution": {"Paddy": 0.6, "Cotton": 0.4}}
        shares = _vote_shares(prior)
        self.assertAlmostEqual(shares["Paddy"], 0.6, places=3)
        self.assertAlmostEqual(shares["Cotton"], 0.4, places=3)

    def test_prior_only_confidence_is_capped(self):
        # No phenology or GEE label: the district share must not become the confidence.
        prior = {"label": "Paddy", "confidence": 0.98, "source": "district_crop_prior",
                 "distribution": {"Paddy": 0.98, "Cotton": 0.02}}
        label, confidence, sources = _fuse_crop_signals(None, None, prior)
        self.assertEqual(label, "Paddy")
        self.assertEqual(sources, ["district_crop_prior"])
        self.assertAlmostEqual(confidence, 0.98 * 0.30 / 0.80, places=3)
        self.assertLessEqual(confidence, 0.375)

    def test_prior_cap_not_applied_when_phenology_votes(self):
        phenology = {"label": "Paddy", "confidence": 0.85, "source": "satellite_phenology"}
        prior = {"label": "Paddy", "confidence": 0.98, "source": "district_crop_prior",
                 "distribution": {"Paddy": 0.98, "Cotton": 0.02}}
        _, confidence, _ = _fuse_crop_signals(phenology, prior)
        self.assertGreater(confidence, 0.9)

    def test_prior_abstains_when_satellite_says_non_crop(self):
        prior = {"label": "Paddy", "confidence": 0.98, "source": "district_crop_prior",
                 "distribution": {"Paddy": 0.98, "Cotton": 0.02}}
        for non_crop in ("Bare Soil", "Water", "Non-Crop"):
            phenology = {"label": non_crop, "confidence": 0.90, "source": "satellite_phenology"}
            label, confidence, sources = _fuse_crop_signals(phenology, None, prior)
            self.assertEqual(label, non_crop)
            self.assertEqual(sources, ["satellite_phenology"])
            self.assertEqual(_vote_shares(phenology, None, prior), {non_crop: 1.0})

    def test_prior_still_votes_for_crop_labels(self):
        phenology = {"label": "Other Crop", "confidence": 0.65, "source": "satellite_phenology"}
        prior = {"label": "Paddy", "confidence": 0.98, "source": "district_crop_prior",
                 "distribution": {"Paddy": 0.98, "Cotton": 0.02}}
        _, _, sources = _fuse_crop_signals(phenology, None, prior)
        self.assertEqual(sources, ["satellite_phenology", "district_crop_prior"])

    def test_retired_synthetic_sources_carry_no_weight(self):
        csv_signal = {"label": "Paddy", "confidence": 0.9, "source": "ground_truth_csv_overlap"}
        ml_signal = {"label": "Paddy", "confidence": 0.9, "source": "csv_trained_ml"}
        phenology = {"label": "Wheat", "confidence": 0.6, "source": "satellite_phenology"}
        label, confidence, sources = _fuse_crop_signals(csv_signal, ml_signal, phenology)
        self.assertEqual(label, "Wheat")
        self.assertEqual(confidence, 1.0)
        self.assertEqual(sources, ["satellite_phenology"])


class DistrictCropPriorTests(unittest.TestCase):
    def test_season_from_ndvi_peak(self):
        self.assertEqual(infer_season("2026-09-10", "2026-07-18", "2026-11-15")[0], "Kharif")
        self.assertEqual(infer_season("2026-02-20", "2025-11-01", "2026-03-01")[0], "Rabi")

    def test_season_from_window_when_peak_ambiguous(self):
        self.assertEqual(infer_season("2026-11-02", "2026-07-18", "2026-11-15")[0], "Kharif")
        self.assertEqual(infer_season(None, "2025-11-20", "2026-03-20")[0], "Rabi")

    def test_test_field_maps_to_barnala_paddy_in_kharif(self):
        signal = DistrictCropPriorService.predict(TEST_FIELD, peak_date="2026-09-05",
                                                  start_date="2026-07-18", end_date="2026-11-15")
        self.assertEqual(signal["district"], "Barnala")
        self.assertEqual(signal["prior_level"], "district")
        self.assertEqual(signal["season"], "Kharif")
        self.assertEqual(signal["label"], "Paddy")
        self.assertGreater(signal["distribution"]["Paddy"], 0.9)
        self.assertAlmostEqual(sum(signal["distribution"].values()), 1.0, places=2)

    def test_test_field_rabi_prior_is_wheat(self):
        signal = DistrictCropPriorService.predict(TEST_FIELD, peak_date="2026-02-15",
                                                  start_date="2025-11-15", end_date="2026-03-15")
        self.assertEqual(signal["season"], "Rabi")
        self.assertEqual(signal["label"], "Wheat")

    def test_field_outside_punjab_uses_state_prior(self):
        delhi = {"type": "Polygon", "coordinates": [[[77.20, 28.60], [77.21, 28.60], [77.21, 28.61], [77.20, 28.61], [77.20, 28.60]]]}
        signal = DistrictCropPriorService.predict(delhi, peak_date="2026-09-05")
        self.assertEqual(signal["prior_level"], "state")
        self.assertEqual(signal["district"], "Punjab")

    def test_cotton_belt_district_has_mixed_kharif_prior(self):
        # Fazilka: roughly 57% paddy / 40% cotton of reported kharif area in 2022-23..2024-25.
        fazilka = {"type": "Point", "coordinates": [74.11, 30.377]}
        signal = DistrictCropPriorService.predict(fazilka, peak_date="2026-08-20")
        self.assertEqual(signal["district"], "Fazilka")
        self.assertGreater(signal["distribution"]["Cotton"], 0.3)


if __name__ == "__main__":
    unittest.main()


def _series(ndvi_by_date, ndwi=-0.2):
    return [{"date": d, "NDVI": v, "NDWI": ndwi, "NDMI": 0.0, "EVI": v, "SAVI": v, "GNDVI": v} for d, v in ndvi_by_date]


KHARIF_DATES = ["2026-05-10", "2026-06-05", "2026-06-20", "2026-07-05", "2026-07-25", "2026-08-15",
                "2026-09-01", "2026-09-20", "2026-10-01", "2026-10-15", "2026-11-01", "2026-11-15"]


class SeasonRuleTests(unittest.TestCase):
    def setUp(self):
        from app.services.crop.season_crop_rules import kharif_signal
        self.kharif_signal = kharif_signal
        self.paddy_ndvi = _series(zip(KHARIF_DATES, [0.8, 0.12, 0.15, 0.3, 0.6, 0.8, 0.85, 0.8, 0.6, 0.3, 0.2, 0.15]))
        self.cotton_ndvi = _series(zip(KHARIF_DATES, [0.7, 0.3, 0.35, 0.45, 0.6, 0.7, 0.72, 0.65, 0.6, 0.5, 0.42, 0.35]))

    def test_flooded_field_is_paddy(self):
        s1 = [{"date": d, "VH": vh, "VV": -12.0} for d, vh in
              [("2026-06-10", -20.0), ("2026-06-25", -27.5), ("2026-07-10", -24.0), ("2026-08-01", -18.0)]]
        signal = self.kharif_signal(self.paddy_ndvi, s1, 2026)
        self.assertEqual(signal["label"], "Paddy")
        self.assertNotIn("distribution", signal)

    def test_unflooded_long_season_is_cotton_or_maize_split(self):
        s1 = [{"date": d, "VH": vh, "VV": -10.0} for d, vh in
              [("2026-06-10", -19.0), ("2026-06-25", -18.5), ("2026-07-10", -18.0), ("2026-08-01", -17.0)]]
        signal = self.kharif_signal(self.cotton_ndvi, s1, 2026)
        self.assertEqual(signal["label"], "Cotton")
        self.assertIn("Maize", signal["distribution"])

    def test_district_shares_break_cotton_maize_tie(self):
        phen = {"label": "Cotton", "confidence": 0.45, "source": "satellite_phenology",
                "distribution": {"Cotton": 0.45, "Maize": 0.35, "Sugarcane": 0.17, "Paddy": 0.03}}
        fazilka = {"label": "Paddy", "confidence": 0.57, "source": "district_crop_prior",
                   "distribution": {"Paddy": 0.57, "Cotton": 0.40, "Maize": 0.001, "Sugarcane": 0.005, "Other Crop": 0.02}}
        hoshiarpur = {"label": "Paddy", "confidence": 0.53, "source": "district_crop_prior",
                      "distribution": {"Paddy": 0.53, "Maize": 0.29, "Sugarcane": 0.17, "Other Crop": 0.01}}
        sangrur = {"label": "Paddy", "confidence": 0.99, "source": "district_crop_prior",
                   "distribution": {"Paddy": 0.988, "Cotton": 0.005, "Maize": 0.001, "Sugarcane": 0.005}}
        self.assertEqual(_fuse_crop_signals(phen, fazilka)[0], "Cotton")
        self.assertEqual(_fuse_crop_signals(phen, hoshiarpur)[0], "Maize")
        # Not flooded in an all-paddy district: most likely direct-seeded rice.
        self.assertEqual(_fuse_crop_signals(phen, sangrur)[0], "Paddy")

    def test_season_window(self):
        from datetime import date
        from unittest import mock
        import app.utils.analysis_window as aw

        class FakeDT:
            @staticmethod
            def now(tz=None):
                import datetime as _dt
                return _dt.datetime(self_date.year, self_date.month, self_date.day, tzinfo=tz)

        for self_date, expected_start in [(date(2026, 11, 20), "2026-05-01"), (date(2027, 2, 10), "2026-10-15")]:
            with mock.patch.object(aw, "datetime", FakeDT):
                self.assertEqual(aw.resolve_crop_season_window(None, None), (expected_start, self_date.isoformat()))
        self.assertEqual(aw.resolve_crop_season_window("2026-08-01", "2026-09-01"), ("2026-08-01", "2026-09-01"))
