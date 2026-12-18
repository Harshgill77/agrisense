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
        self.assertEqual(confidence, 0.85)   # the satellite rule's own level, not the 0.99 vote share

    def test_district_statistics_cannot_raise_confidence(self):
        # Paddy flood rule (0.88) in Sangrur (98% paddy): the vote share is 0.99, the shown confidence 0.88.
        flood = {"label": "Paddy", "confidence": 0.88, "source": "satellite_phenology"}
        sangrur = {"label": "Paddy", "confidence": 0.98, "source": "district_crop_prior",
                   "distribution": {"Paddy": 0.98, "Cotton": 0.01, "Other Crop": 0.01}}
        self.assertGreater(_vote_shares(flood, None, sangrur)["Paddy"], 0.98)
        self.assertEqual(_fuse_crop_signals(flood, None, sangrur)[1], 0.88)
        # ...but a district where the crop is less common can lower it (Fazilka: 57% paddy).
        fazilka = {"label": "Paddy", "confidence": 0.57, "source": "district_crop_prior",
                   "distribution": {"Paddy": 0.57, "Cotton": 0.40, "Other Crop": 0.03}}
        self.assertLess(_fuse_crop_signals(flood, None, fazilka)[1], 0.88)

    def test_nothing_shown_above_90_percent(self):
        water = {"label": "Water", "confidence": 0.95, "source": "satellite_phenology"}
        self.assertEqual(_fuse_crop_signals(water)[1], 0.90)

    def test_split_vote_keeps_rule_confidence_after_tiebreak(self):
        phen = {"label": "Cotton", "confidence": 0.45, "source": "satellite_phenology",
                "distribution": {"Cotton": 0.45, "Maize": 0.35, "Sugarcane": 0.17, "Paddy": 0.03}}
        fazilka = {"label": "Paddy", "confidence": 0.57, "source": "district_crop_prior",
                   "distribution": {"Paddy": 0.57, "Cotton": 0.40, "Maize": 0.001, "Sugarcane": 0.005, "Other Crop": 0.02}}
        label, confidence, _ = _fuse_crop_signals(phen, fazilka)
        self.assertEqual((label, confidence), ("Cotton", 0.45))   # cotton vs maize can't be told apart from orbit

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
        self.assertEqual(confidence, 0.6)   # a lone source no longer becomes 100%
        self.assertEqual(sources, ["satellite_phenology"])


class DistrictCropPriorTests(unittest.TestCase):
    def test_no_punjab_statistics_outside_punjab(self):
        # Pokaran, Rajasthan
        ring = [[71.9431, 27.8184], [71.9454, 27.8184], [71.9454, 27.8203], [71.9431, 27.8203], [71.9431, 27.8184]]
        prior = DistrictCropPriorService.predict({"type": "Polygon", "coordinates": [ring]}, season="Kharif")
        self.assertEqual((prior["label"], prior["status"]), ("Unknown", "outside_punjab"))
        self.assertEqual(_fuse_crop_signals(None, None, prior)[0], "Unknown")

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

    def test_field_outside_punjab_gets_no_prior(self):
        # Until 20 Nov 2026 this used the Punjab state shares, so a Rajasthan desert plot came out "Paddy".
        delhi = {"type": "Polygon", "coordinates": [[[77.20, 28.60], [77.21, 28.60], [77.21, 28.61], [77.20, 28.61], [77.20, 28.60]]]}
        signal = DistrictCropPriorService.predict(delhi, peak_date="2026-09-05")
        self.assertEqual(signal["status"], "outside_punjab")
        self.assertEqual(signal["label"], "Unknown")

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

    def test_empty_land_with_weeds_is_not_paddy_even_if_radar_reads_low(self):
        # Gill, Ludhiana (Nov 2026): empty plot, peak NDVI 0.48; smooth bare soil read -23.8 dB VH in June.
        weeds = _series(zip(KHARIF_DATES, [0.21, 0.33, 0.36, 0.44, 0.48, 0.41, 0.33, 0.40, 0.29, 0.37, 0.25, 0.23]))
        s1 = [{"date": d, "VH": vh, "VV": -15.0} for d, vh in
              [("2026-06-02", -23.5), ("2026-06-11", -23.8), ("2026-07-07", -19.4), ("2026-08-01", -18.5)]]
        signal = self.kharif_signal(weeds, s1, 2026)
        self.assertEqual(signal["label"], "Bare Soil")
        self.assertIn("empty", signal["reason"])
        sangrur = {"label": "Paddy", "confidence": 0.99, "source": "district_crop_prior",
                   "distribution": {"Paddy": 0.988, "Cotton": 0.005, "Maize": 0.001, "Sugarcane": 0.005}}
        self.assertEqual(_fuse_crop_signals(signal, sangrur)[0], "Bare Soil")   # the paddy district prior abstains

    def test_low_greenness_early_in_season_is_not_called_empty(self):
        # Mid-August: a late-transplanted crop may still be small, so don't call the field empty yet.
        young = _series(zip(KHARIF_DATES[:6], [0.21, 0.15, 0.2, 0.3, 0.38, 0.45]))
        signal = self.kharif_signal(young, [], 2026)
        self.assertNotEqual((signal or {}).get("label"), "Bare Soil")

    def test_desert_sand_is_bare_soil_not_flooded_paddy(self):
        # Pokaran, Rajasthan: dry sand read -26.8 dB VH once; greenness never passed 0.29.
        sand = _series(zip(KHARIF_DATES, [0.10, 0.07, 0.08, 0.14, 0.14, 0.26, 0.27, 0.27, 0.29, 0.28, 0.26, 0.26]))
        s1 = [{"date": d, "VH": vh, "VV": -14.0} for d, vh in
              [("2026-06-12", -26.8), ("2026-06-24", -20.8), ("2026-07-13", -24.3), ("2026-08-06", -23.3)]]
        self.assertEqual(self.kharif_signal(sand, s1, 2026)["label"], "Bare Soil")

    def test_harvested_paddy_is_not_seedling_when_weeds_regrow(self):
        from app.services.crop.growth_stage_service import detect_growth_stage
        # Near Gill, Ludhiana: peak 0.82 in August, cut by November, weeds 0.17 -> 0.23.
        s2 = _series(zip(["2026-05-20", "2026-06-20", "2026-07-20", "2026-08-09", "2026-09-10", "2026-10-10",
                          "2026-11-02", "2026-11-07", "2026-11-17"],
                         [0.24, 0.20, 0.59, 0.82, 0.69, 0.61, 0.17, 0.20, 0.23]))
        self.assertEqual(detect_growth_stage("Paddy", s2, [])["stage"], "Harvest")
        # Young wheat in December after a paddy peak in October (Rabi window) is not "harvested".
        wheat = _series(zip(["2025-10-16", "2025-10-26", "2025-11-20", "2025-12-05", "2025-12-15"],
                            [0.65, 0.40, 0.18, 0.22, 0.30]))
        self.assertNotEqual(detect_growth_stage("Wheat", wheat, [])["stage"], "Harvest")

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

    def test_header_season_matches_crop_analysis_season(self):
        import asyncio
        from datetime import date, timedelta
        from app.services.season_service import SeasonService
        from app.utils.analysis_window import crop_season_for

        day = date(2026, 1, 1)
        while day < date(2028, 1, 1):
            season, start, _ = crop_season_for(day)
            header = asyncio.run(SeasonService.get_current_season(day.isoformat()))
            if day.month >= 11:
                # November-December: the Rabi season has started; each field is checked for a standing
                # Kharif crop (see test_december_*), so only the header and window season are compared.
                self.assertEqual((header["season_type"], season), ("Rabi", "Rabi"), day)
            else:
                analysis_season, _ = infer_season(None, start.isoformat(), day.isoformat())
                self.assertEqual((header["season_type"], season), (analysis_season, analysis_season), day)
            day += timedelta(days=5)
        self.assertEqual(asyncio.run(SeasonService.get_current_season("2026-10-20"))["season_name"], "Kharif Season 2026")
        self.assertEqual(asyncio.run(SeasonService.get_current_season("2026-12-14"))["season_name"], "Rabi Season 2026-2027")
        self.assertEqual(asyncio.run(SeasonService.get_current_season("2027-02-10"))["season_name"], "Rabi Season 2026-2027")


DEC_DATES = KHARIF_DATES[:10] + ["2026-10-25", "2026-11-04", "2026-11-14", "2026-11-24", "2026-12-04", "2026-12-12"]
PADDY_THEN_WHEAT = [0.8, 0.12, 0.15, 0.3, 0.6, 0.8, 0.85, 0.8, 0.6, 0.45, 0.25, 0.16, 0.18, 0.27, 0.36, 0.45]
FLOOD_S1 = [{"date": d, "VH": vh, "VV": -12.0, "VV_VH_ratio": -12.0 - vh} for d, vh in
            [("2026-06-10", -20.0), ("2026-06-25", -27.5), ("2026-07-10", -24.0), ("2026-08-01", -18.0)]]


class EarlyRabiTests(unittest.TestCase):
    """December 2026: most Punjab fields have young wheat, but the app still showed the harvested paddy."""

    def _phenology(self, ndvi, end="2026-12-14"):
        from app.services.analysis.crop_analysis_service import _evaluate_phenological_crop_signal, _season_for_field
        from app.services.crop.crop_features import extract_features
        s2 = _series(zip(DEC_DATES, ndvi))
        season, _ = _season_for_field(s2, "2026-05-01", end, None, True)
        return season, _evaluate_phenological_crop_signal(extract_features(s2, FLOOD_S1), s2, FLOOD_S1, season=season, end_date=end)

    def test_december_wheat_after_paddy_is_wheat_not_paddy(self):
        season, signal = self._phenology(PADDY_THEN_WHEAT)
        self.assertEqual(season, "Rabi")
        self.assertEqual(signal["label"], "Wheat")

    def test_december_standing_sugarcane_stays_kharif(self):
        cane = [0.45, 0.55, 0.6, 0.65, 0.7, 0.75, 0.78, 0.8, 0.78, 0.75, 0.72, 0.7, 0.68, 0.66, 0.65, 0.63]
        season, signal = self._phenology(cane)
        self.assertEqual(season, "Kharif")
        self.assertNotEqual((signal or {}).get("label"), "Wheat")

    def test_just_sown_field_is_left_to_district_statistics(self):
        from app.services.crop.growth_stage_service import detect_growth_stage
        from app.services.crop.season_crop_rules import post_harvest_obs
        sown = PADDY_THEN_WHEAT[:12] + [0.15, 0.16, 0.17, 0.18]
        season, signal = self._phenology(sown)
        self.assertEqual(season, "Rabi")
        self.assertIsNone(signal)   # not visible yet: the district prior decides, with low confidence
        stage = detect_growth_stage("Wheat", post_harvest_obs(_series(zip(DEC_DATES, sown)), 2026), [])
        self.assertEqual(stage["stage"], "Sowing")

    def test_weeds_after_harvest_are_not_called_wheat(self):
        # Near Gill, Ludhiana: weeds on a cut paddy field rise only 0.17 -> 0.23.
        weeds = PADDY_THEN_WHEAT[:12] + [0.17, 0.19, 0.21, 0.23]
        season, signal = self._phenology(weeds)
        self.assertEqual(season, "Rabi")
        self.assertIsNone(signal)

    def test_young_wheat_three_weeks_after_burnt_field(self):
        # Faridkot, Dec 2026: burnt field 0.03, young wheat 0.27 three weeks later.
        young = PADDY_THEN_WHEAT[:12] + [0.03, 0.12, 0.22, 0.27]
        season, signal = self._phenology(young)
        self.assertEqual((season, signal["label"], signal["confidence"]), ("Rabi", "Wheat", 0.55))

    def test_wheat_stage_counts_from_post_harvest_low(self):
        from app.services.crop.growth_stage_service import detect_growth_stage
        from app.services.crop.season_crop_rules import post_harvest_obs
        rabi = post_harvest_obs(_series(zip(DEC_DATES, PADDY_THEN_WHEAT)), 2026)
        self.assertEqual(rabi[0]["date"], "2026-11-04")
        stage = detect_growth_stage("Wheat", rabi, [])
        self.assertEqual((stage["sowing_date"], stage["days_since_sowing"], stage["stage"]), ("2026-11-04", 38, "Vegetative"))
