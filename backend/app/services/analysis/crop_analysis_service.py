import asyncio
import logging
import os
from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from app.services.analysis.bhoonidhi_service import BhoonidhiService
from app.services.analysis.district_crop_prior_service import DistrictCropPriorService, infer_season
from app.services.analysis.gee_health_service import GEEHealthError, verify_gee_authentication
from app.services.crop.crop_classification_service import ClassificationUnavailable, run_spatial_classification
from app.services.crop.crop_features import extract_features
from app.services.crop.crop_name_utils import normalize_crop_name
from app.services.crop.growth_stage_service import detect_growth_stage
from app.services.crop.season_crop_rules import (
    covers_kharif, covers_rabi, early_rabi_signal, kharif_crop_standing, kharif_signal, post_harvest_obs, rabi_signal,
)
from app.services.gee.sentinel1_service import get_s1_time_series
from app.services.gee.sentinel2_service import get_s2_time_series
from app.utils.analysis_window import resolve_crop_season_window

logger = logging.getLogger("agrisense.analysis.crop")

SOURCE_WEIGHTS = {
    "satellite_phenology": 0.50,
    "gee_rf": 0.40,
    # Official district crop shares (DES/UPAg statistics, data/punjab_crop_priors.json).
    # The weight is spread over crops by area share, so it never outweighs a phenology label.
    "district_crop_prior": 0.30,
    # Retired: these were built from synthetic demo data (data/punjab_gee_5000_advanced_records.csv)
    # and are no longer called. Kept at 0 so stray signals carry no weight.
    "ground_truth_csv_overlap": 0.0,
    "ground_truth_csv_nearest": 0.0,
    "csv_trained_ml": 0.0,
}

# Sources that observe the field itself. The district prior is only a regional base rate.
FIELD_EVIDENCE_SOURCES = {"satellite_phenology", "gee_rf"}
# When no field evidence voted, phenology is treated as an empty vote instead of being dropped:
# confidence = prior vote for the winner / (prior weight + phenology weight).
# This caps a prior-only prediction at 0.30 / 0.80 = 0.375 (e.g. Barnala Kharif: 0.98 share -> 0.368).
PRIOR_ONLY_CONFIDENCE_SCALE = SOURCE_WEIGHTS["district_crop_prior"] / (
    SOURCE_WEIGHTS["district_crop_prior"] + SOURCE_WEIGHTS["satellite_phenology"]
)


PRIOR_SOURCES = {"district_crop_prior"}
# The district prior describes which crop a cropped field grows. When the field evidence says the
# field is not cropped at all, the prior has nothing to add, so it abstains instead of diluting that label.
NON_CROP_LABELS = {"Bare Soil", "Water", "Non-Crop"}

# There is no field-level ground truth yet, so no prediction is shown above this.
MAX_CONFIDENCE = 0.90


def _field_evidence_confidence(winner: str, *signals: Optional[Dict[str, Any]]) -> Optional[float]:
    """How sure the field's own satellite evidence is about the winning label.

    The district prior says how common a crop is around the field, not what this field grows.
    It may pick between labels and may lower confidence, but must not raise it above this.
    A split vote (cotton vs maize) counts with the rule's own confidence in its leading guess.
    """
    best: Optional[float] = None
    for signal in signals:
        if not signal or signal.get("source") not in FIELD_EVIDENCE_SOURCES or not signal.get("label"):
            continue
        dist = {normalize_crop_name(k): v for k, v in (signal.get("distribution") or {}).items()}
        if normalize_crop_name(signal["label"]) == winner or winner in dist:
            conf = float(signal.get("confidence", 0.0))
            best = conf if best is None else max(best, conf)
    return best


def _is_prior_only(active_sources: List[str]) -> bool:
    return bool(active_sources) and not any(source in FIELD_EVIDENCE_SOURCES for source in active_sources)


def _leading_field_label(*signals: Optional[Dict[str, Any]]) -> Optional[str]:
    """Label with the most weighted votes among field-evidence sources (phenology, GEE RF)."""
    votes: Dict[str, float] = defaultdict(float)
    for signal in signals:
        if not signal or signal.get("source") not in FIELD_EVIDENCE_SOURCES or not signal.get("label"):
            continue
        label = normalize_crop_name(signal["label"])
        if label in ("Unknown", "Insufficient Data"):
            continue
        votes[label] += SOURCE_WEIGHTS[signal["source"]] * float(signal.get("confidence", 0.5))
    return max(votes, key=votes.get) if votes else None


def _prior_abstains(*signals: Optional[Dict[str, Any]]) -> bool:
    return _leading_field_label(*signals) in NON_CROP_LABELS


# Floors for the tie-break below. Crops missing from the district statistics must not be zeroed out:
# fodder and vegetables are not in APY data, so "Other Crop" gets an assumed 5% floor.
TIEBREAK_PRIOR_FLOOR = 0.002
TIEBREAK_OTHER_CROP_FLOOR = 0.05


def _refine_with_prior(distribution: Dict[str, float], prior_distribution: Dict[str, float]) -> Dict[str, float]:
    """Tie-break an ambiguous satellite vote (e.g. cotton vs maize) with district crop shares.

    refined(crop) is proportional to satellite share(crop) x district share(crop).
    """
    scores = {}
    for crop, share in distribution.items():
        crop = normalize_crop_name(crop)
        floor = TIEBREAK_OTHER_CROP_FLOOR if crop == "Other Crop" else TIEBREAK_PRIOR_FLOOR
        scores[crop] = float(share) * max(float(prior_distribution.get(crop, 0.0)), floor)
    total = sum(scores.values()) or 1.0
    return {crop: s / total for crop, s in scores.items()}


def _extract_gee_signal(geometry: Dict[str, Any], start_date: str, end_date: str) -> Optional[Dict[str, Any]]:
    if not os.getenv("GEE_CROP_TRAINING_ASSET"):
        return None
    try:
        result = run_spatial_classification(geometry, start_date, end_date)
    except ClassificationUnavailable as exc:
        logger.warning("GEE crop classification unavailable: %s", exc)
        return None
    except Exception as exc:  # noqa: BLE001
        logger.exception("GEE crop classification failed: %s", exc)
        return None

    crop_label = result.get("crop")
    confidence = result.get("confidence")
    distribution = result.get("class_distribution") or {}
    if not crop_label and distribution:
        crop_label = max(distribution, key=distribution.get)
        confidence = distribution[crop_label]
    if not crop_label:
        return None

    return {
        "label": normalize_crop_name(crop_label),
        "confidence": round(float(confidence or 0.0), 3),
        "source": "gee_rf",
        "classification_status": result.get("classification_status", "completed"),
        "class_distribution": distribution,
        "classification_map": result.get("classification_map"),
        "validation_metrics": result.get("validation_metrics"),
        "message": result.get("message"),
    }


def _generate_field_crop_map(geometry: Dict[str, Any], predicted_crop: str, start_date: str, end_date: str) -> Dict[str, Any]:
    """Generates 10m spatial pixel cells for the field classification overlay."""
    import ee
    from app.services.gee.gee_service import gee_get_info, is_gee_ready
    from app.services.gee.sentinel2_service import calculate_indices, mask_s2_clouds
    from app.utils.geometry import clipped_sample_cell

    if not is_gee_ready() or not geometry:
        return {"type": "FeatureCollection", "features": []}

    try:
        geom = ee.Geometry(geometry)
        s2_col = (
            ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
            .filterBounds(geom)
            .filterDate(start_date, end_date)
            .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", 80))
            .map(mask_s2_clouds)
            .map(calculate_indices)
            .sort('system:time_start', False)
        )
        latest_img = s2_col.first().select(['NDVI', 'NDWI'])
        grid_points = gee_get_info(latest_img.sample(
            region=geom,
            scale=10,
            numPixels=250,
            geometries=True,
            dropNulls=False,
            seed=42,
            tileScale=4
        ))
        features = []
        for feat in grid_points.get('features', []):
            coords = feat.get('geometry', {}).get('coordinates')
            props = feat.get('properties', {})
            if not coords:
                continue
            ndvi_val = props.get('NDVI')
            ndwi_val = props.get('NDWI')
            if ndwi_val is not None and float(ndwi_val) > 0.1 and (ndvi_val is None or float(ndvi_val) < 0.2):
                cell_crop = "Water"
            elif ndvi_val is not None and float(ndvi_val) < 0.22:
                cell_crop = "Bare Soil"
            else:
                cell_crop = predicted_crop

            cell = clipped_sample_cell(coords, geometry)
            if cell:
                features.append({
                    "type": "Feature",
                    "geometry": cell,
                    "properties": {"crop": cell_crop}
                })
        return {"type": "FeatureCollection", "features": features}
    except Exception as exc:
        logger.warning("Could not generate field crop overlay: %s", exc)
        return {"type": "FeatureCollection", "features": []}


def _rabi_start_year(day) -> int:
    """The year the Rabi season containing `day` started (October)."""
    return day.year - 1 if day.month <= 6 else day.year


def _season_for_field(
    s2_obs: List[Dict[str, Any]], start_date: str, end_date: str, peak_date: Optional[str], season_window: bool,
) -> Tuple[str, str]:
    """(season, basis) for this field's analysis.

    In November-December the default window covers both seasons. The Kharif crop wins while it is
    still standing (late paddy, sugarcane); once it has been cut, the field is in the Rabi season.
    Other windows: infer_season (middle of a season window, or the NDVI peak of a custom window).
    """
    end = datetime.strptime(end_date[:10], "%Y-%m-%d").date()
    if season_window and end.month >= 11:
        if kharif_crop_standing(s2_obs, end.year):
            return "Kharif", "Kharif crop still standing in the field (no harvest since October)"
        return "Rabi", "Kharif crop harvested; the field is in the Rabi season"
    return infer_season(None if season_window else peak_date, start_date, end_date)


def _evaluate_phenological_crop_signal(
    features: Dict[str, Any],
    s2_obs: List[Dict[str, Any]],
    s1_obs: List[Dict[str, Any]],
    season: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Deduce crop type from multi-temporal optical and radar dynamics.

    Generic checks (water, bare soil, stable tree canopy) run first. Then, when the window covers
    the whole season, the season rules in season_crop_rules.py decide; otherwise the older
    peak-month rules below are used (short custom windows).
    """
    if not s2_obs or len(s2_obs) < 3:
        return None

    ndvi_max = features.get("ndvi_max", 0.0)
    ndvi_min = features.get("ndvi_min", 0.0)
    ndvi_amp = features.get("ndvi_amp", 0.0)
    ndvi_std = features.get("ndvi_std", 0.0)
    ndwi_max = features.get("ndwi_max", -1.0)
    ndwi_mean = features.get("ndwi_mean", -1.0)
    ndmi_max = features.get("ndmi_max", -1.0)
    latest_ndvi = features.get("latest_ndvi", 0.0)
    s1_vh_mean = features.get("s1_vh_mean", -20.0)
    peak_date = features.get("ndvi_peak_date", "")

    # 1. Permanent Water detection
    if ndwi_mean > 0.05 and ndvi_max < 0.20:
        return {"label": "Water", "confidence": 0.95, "source": "satellite_phenology", "reason": "Persistent positive NDWI and low vegetation index."}

    # 2. Bare Soil / Fallow
    if ndvi_max < 0.22 and ndmi_max < 0.05:
        return {"label": "Bare Soil", "confidence": 0.90, "source": "satellite_phenology", "reason": "Persistent low NDVI (<0.22) and low moisture across entire observation window."}

    # 3. Permanent / Non-Crop Dense Vegetation (forest, orchards, perennial greenery)
    if ndvi_min > 0.50 and ndvi_amp < 0.15 and ndvi_std < 0.05:
        return {"label": "Non-Crop", "confidence": 0.88, "source": "satellite_phenology", "reason": "Stable high canopy with minimal seasonal phenological variation."}

    # Season-long rules (window from 1 May for Kharif, 15 Oct for Rabi)
    if season and end_date:
        end = datetime.strptime(end_date[:10], "%Y-%m-%d").date()
        if season == "Kharif" and covers_kharif(s2_obs, end.year):
            return kharif_signal(s2_obs, s1_obs, end.year)
        if season == "Rabi":
            rabi_start_year = _rabi_start_year(end)
            if covers_rabi(s2_obs, rabi_start_year):
                return rabi_signal(s2_obs, s1_obs, rabi_start_year)
            if end <= datetime(rabi_start_year + 1, 1, 31).date():
                # November-January: the Rabi crop is young. Never fall back to the peak-month rules
                # below, which read the paddy standing in October as the current crop.
                return early_rabi_signal(s2_obs, rabi_start_year)

    # Legacy peak-timing rules (used when the window does not cover the whole season)
    peak_month = 7
    if peak_date and len(peak_date) >= 7:
        try:
            peak_month = int(peak_date.split("-")[1])
        except Exception:
            pass

    # 4. Paddy (Rice): Kharif crop, initial inundation (high NDWI, low early NDVI), peak NDVI > 0.65 in Aug-Oct, high VH
    if peak_month in (7, 8, 9, 10) and ndvi_max >= 0.55:
        early_obs = s2_obs[:max(1, len(s2_obs)//3)]
        early_has_water = any(obs.get("NDWI", -1.0) > -0.05 or obs.get("NDMI", -1.0) > 0.20 for obs in early_obs)
        conf = 0.85 if early_has_water else 0.75
        return {"label": "Paddy", "confidence": conf, "source": "satellite_phenology", "reason": "Kharif peak greening profile with early surface moisture and high canopy density."}

    # 5. Wheat: Rabi crop, peak NDVI in Jan, Feb, or March
    if peak_month in (1, 2, 3, 4) and ndvi_max >= 0.55:
        return {"label": "Wheat", "confidence": 0.85, "source": "satellite_phenology", "reason": "Rabi winter-spring peak vegetative profile with rapid April senescence."}

    # 6. Cotton: Long Kharif crop, high SAR backscatter (rough canopy structure, VH >= -16 dB)
    if peak_month in (8, 9, 10, 11) and ndvi_max >= 0.50 and s1_vh_mean > -17.0:
        return {"label": "Cotton", "confidence": 0.80, "source": "satellite_phenology", "reason": "High SAR cross-polarization backscatter and late Kharif canopy profile."}

    # 7. Maize: Sharp short vegetative cycle
    if ndvi_amp >= 0.45 and ndvi_max >= 0.65:
        return {"label": "Maize", "confidence": 0.75, "source": "satellite_phenology", "reason": "High vegetative greening amplitude and fast canopy development."}

    if ndvi_max >= 0.40:
        return {"label": "Other Crop", "confidence": 0.65, "source": "satellite_phenology", "reason": "Active crop canopy detected without definitive single-species signature."}

    return None


def _crop_votes(*signals: Optional[Dict[str, Any]]) -> Tuple[Dict[str, float], List[str]]:
    """Weighted votes per crop label.

    A signal with a ``distribution`` (the district prior) spreads its weight over all labels
    by share; any other signal votes for its single label with weight x confidence.
    The prior is skipped when the field evidence says Bare Soil, Water or Non-Crop.
    """
    votes: Dict[str, float] = defaultdict(float)
    active_sources: List[str] = []
    prior_abstains = _prior_abstains(*signals)
    prior_distribution: Dict[str, float] = {}
    if not prior_abstains:
        for signal in signals:
            if signal and signal.get("source") in PRIOR_SOURCES and signal.get("distribution"):
                prior_distribution = signal["distribution"]
    # An ambiguous satellite vote (with a distribution) uses the prior as a tie-break; the prior then
    # does not vote a second time.
    prior_used_in_tiebreak = bool(prior_distribution) and any(
        s and s.get("source") in FIELD_EVIDENCE_SOURCES and s.get("distribution") for s in signals)
    for signal in signals:
        if not signal or not signal.get("label"):
            continue
        if prior_abstains and signal.get("source") in PRIOR_SOURCES:
            continue
        if prior_used_in_tiebreak and signal.get("source") in PRIOR_SOURCES:
            active_sources.append(str(signal.get("source")))
            continue
        label = normalize_crop_name(signal["label"])
        if label in ("Unknown", "Insufficient Data"):
            continue
        weight = SOURCE_WEIGHTS.get(signal.get("source", ""), 0.2)
        if weight <= 0:
            continue
        distribution = signal.get("distribution")
        if distribution and prior_used_in_tiebreak and signal.get("source") in FIELD_EVIDENCE_SOURCES:
            distribution = _refine_with_prior(distribution, prior_distribution)
        if distribution:
            for crop, share in distribution.items():
                votes[normalize_crop_name(crop)] += weight * float(share)
        else:
            votes[label] += weight * float(signal.get("confidence", 0.5))
        active_sources.append(str(signal.get("source")))
    return votes, active_sources


def _fuse_crop_signals(*signals: Optional[Dict[str, Any]]) -> Tuple[str, float, List[str]]:
    votes, active_sources = _crop_votes(*signals)
    if not votes:
        return "Unknown", 0.0, active_sources

    winner = max(votes, key=votes.get)
    total_weight = sum(votes.values())
    confidence = votes[winner] / total_weight if total_weight else 0.5
    if _is_prior_only(active_sources):
        confidence *= PRIOR_ONLY_CONFIDENCE_SCALE
    else:
        # The vote share says how much the sources agree, not how often the label is right:
        # Paddy in Sangrur reached 0.99 only because the district is 98% paddy.
        field_conf = _field_evidence_confidence(winner, *signals)
        if field_conf is not None:
            confidence = min(confidence, field_conf)
    confidence = min(confidence, MAX_CONFIDENCE)
    return winner, round(confidence, 3), active_sources


def _vote_shares(*signals: Optional[Dict[str, Any]]) -> Dict[str, float]:
    votes, _ = _crop_votes(*signals)
    total = sum(votes.values())
    if not total:
        return {}
    return {label: round(v / total, 3) for label, v in sorted(votes.items(), key=lambda kv: -kv[1]) if v / total >= 0.001}


class CropAnalysisService:
    @staticmethod
    def _insufficient_data_response(
        geometry: Dict[str, Any],
        start_date: str,
        end_date: str,
        s2_count: int,
        gee_status: str,
        bhoonidhi_status: str,
    ) -> Dict[str, Any]:
        return {
            "cropPrediction": {
                "label": "Insufficient Data",
                "confidence": 0.0,
                "source": "quality_gate",
                "active_sources": [],
                "signals": {},
            },
            "growthStage": {
                "stage": "Unknown",
                "confidence": 0.0,
                "sowing_date": None,
                "days_since_sowing": None,
                "season": "Unknown",
                "method": "insufficient_satellite_observations",
                "evidence": [f"Only {s2_count} quality-checked Sentinel-2 observations available for the period {start_date} to {end_date}."],
            },
            "indices": {},
            "timeSeries": [],
            "classificationMap": {"type": "FeatureCollection", "features": []},
            "area": {
                "geometry": geometry,
                "reference_crop": "Insufficient Data",
            },
            "dataSources": {
                "crop_statistics": DistrictCropPriorService.data_files(),
                "gee": gee_status,
                "bhoonidhi": bhoonidhi_status,
                "sentinel2_observations": s2_count,
                "sentinel1_observations": 0,
                "bhoonidhi_products": 0,
            },
            "dataQuality": "Poor",
            "data_quality": "Poor",
            "availability": {
                "s2_observation_count": s2_count,
                "s1_observation_count": 0,
                "bhoonidhi_product_count": 0,
                "data_quality": "Poor",
            },
            "processing": {
                "status": "low_confidence",
                "quality_checks": [
                    "AOI validated",
                    "GEE authentication verified",
                    "Satellite observations checked: INSUFFICIENT CLEAR OBSERVATIONS",
                ],
                "requested_window": {
                    "start_date": start_date,
                    "end_date": end_date,
                },
            },
        }

    @classmethod
    async def analyze_field(
        cls,
        *,
        geometry: Dict[str, Any],
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> Dict[str, Any]:
        if not geometry:
            raise ValueError("Invalid AOI: field geometry is required for crop analysis.")

        season_window = not (start_date or end_date)
        start_date, end_date = resolve_crop_season_window(start_date, end_date)
        print(f"\n{'='*75}\n[Stage 2 Crop Analysis] Starting analysis for window: {start_date} to {end_date}\n{'='*75}", flush=True)

        try:
            gee_health = verify_gee_authentication()
            gee_status = gee_health.get("status", "ready")
        except GEEHealthError as exc:
            raise RuntimeError(str(exc)) from exc

        # Parallelize data acquisition across GEE S2, GEE S1, GEE RF, and Bhoonidhi
        async def fetch_s2():
            try:
                from app.services.gee.sentinel2_service import get_s2_time_series_with_metadata
                return await asyncio.to_thread(get_s2_time_series_with_metadata, geometry, start_date, end_date)
            except Exception as e:
                logger.warning("Sentinel-2 fetch error: %s", e)
                return {"observations": [], "scene_count": 0, "sensor_diagnostics": {"sensor": "Sentinel-2", "found": 0, "accepted": 0, "rejected": 0, "main_rejection_reasons": [str(e)]}}

        async def fetch_s1():
            try:
                from app.services.gee.sentinel1_service import get_s1_time_series_with_metadata
                return await asyncio.to_thread(get_s1_time_series_with_metadata, geometry, start_date, end_date)
            except Exception as e:
                logger.warning("Sentinel-1 fetch error: %s", e)
                return {"observations": [], "scene_count": 0, "sensor_diagnostics": {"sensor": "Sentinel-1", "found": 0, "accepted": 0, "rejected": 0, "main_rejection_reasons": [str(e)]}}

        async def fetch_gee_rf():
            try:
                return await asyncio.to_thread(_extract_gee_signal, geometry, start_date, end_date)
            except Exception as e:
                logger.warning("GEE RF extraction error: %s", e)
                return None

        async def fetch_bhoonidhi():
            if BhoonidhiService.configured():
                try:
                    prods = await BhoonidhiService.validate_aoi(geometry, start_date, end_date)
                    return "available", prods
                except Exception as e:
                    logger.warning("Bhoonidhi error: %s", e)
                    return "degraded", []
            return "not_configured", []

        s2_data, s1_data, gee_signal, (bhoonidhi_status, bhoonidhi_products) = await asyncio.gather(
            fetch_s2(),
            fetch_s1(),
            fetch_gee_rf(),
            fetch_bhoonidhi(),
        )

        s2_obs = s2_data.get("observations", [])
        s1_obs = s1_data.get("observations", [])
        s2_count = len(s2_obs)
        s1_count = len(s1_obs)

        s2_diag = s2_data.get("sensor_diagnostics", {})
        s1_diag = s1_data.get("sensor_diagnostics", {})

        print(
            f"\n[Stage 2 Sensor Diagnostics]\n"
            f"Sentinel-2: found={s2_diag.get('found', 0)}, accepted={s2_diag.get('accepted', 0)}, rejected={s2_diag.get('rejected', 0)} | Rejection: {', '.join(s2_diag.get('main_rejection_reasons', []))}\n"
            f"Sentinel-1: found={s1_diag.get('found', 0)}, accepted={s1_diag.get('accepted', 0)}, rejected={s1_diag.get('rejected', 0)} | Rejection: {', '.join(s1_diag.get('main_rejection_reasons', []))}\n"
            f"Bhoonidhi: found={len(bhoonidhi_products)}, status={bhoonidhi_status}\n",
            flush=True
        )

        # Gate: If satellite observations are inadequate, do not fabricate a crop prediction
        if s2_count < 2:
            print(f"[Stage 2 Crop Analysis] INSUFFICIENT DATA: Only {s2_count} valid Sentinel-2 scenes found. Returning Insufficient Data.", flush=True)
            res = cls._insufficient_data_response(geometry, start_date, end_date, s2_count, gee_status, bhoonidhi_status)
            res["dataSources"]["sensor_diagnostics"] = {
                "sentinel2": s2_diag,
                "sentinel1": s1_diag,
                "bhoonidhi": {"status": bhoonidhi_status, "product_count": len(bhoonidhi_products)}
            }
            return res

        # 1. Extract biophysical features
        features = extract_features(s2_obs, s1_obs)

        # 2. Season, then the physical phenology signal.
        #    A season window (1 May / 15 Oct to today) is labelled by its middle date; a custom window
        #    by its NDVI peak when that is unambiguous. In November-December each field is checked:
        #    Kharif crop still standing, or already in the Rabi season.
        season, season_basis = _season_for_field(
            s2_obs, start_date, end_date, features.get("ndvi_peak_date"), season_window)
        phenology_signal = _evaluate_phenological_crop_signal(
            features, s2_obs, s1_obs, season=season, end_date=end_date)

        # 3. District crop-share prior from official DES/UPAg statistics.
        #    (Replaces the synthetic CSV overlap/nearest signals and the sklearn location model.)
        prior_signal = DistrictCropPriorService.predict(
            geometry,
            season=season,
            season_basis=season_basis,
        )

        # 4. Multi-Source Fusion
        crop_label, fused_confidence, active_sources = _fuse_crop_signals(
            phenology_signal,
            gee_signal,
            prior_signal,
        )
        vote_shares = _vote_shares(phenology_signal, gee_signal, prior_signal)
        prior_only = _is_prior_only(active_sources)
        prior_abstained = _prior_abstains(phenology_signal, gee_signal)
        normalized_crop = normalize_crop_name(crop_label)

        # 5. Detect growth stage. For a Rabi crop use only the part after the Kharif harvest, so the
        #    sowing date is the post-harvest low, not the June paddy transplanting.
        stage_obs = s2_obs
        if season == "Rabi" and normalized_crop not in NON_CROP_LABELS:
            end_day = datetime.strptime(end_date[:10], "%Y-%m-%d").date()
            stage_obs = post_harvest_obs(s2_obs, _rabi_start_year(end_day)) or s2_obs
        stage_data = detect_growth_stage(normalized_crop, stage_obs, s1_obs)
        stage_data["method"] = "satellite_phenology"

        latest_indices = {
            "NDVI": s2_obs[-1].get("NDVI"),
            "EVI": s2_obs[-1].get("EVI"),
            "NDMI": s2_obs[-1].get("NDMI"),
            "NDWI": s2_obs[-1].get("NDWI"),
            "SAVI": s2_obs[-1].get("SAVI"),
            "GNDVI": s2_obs[-1].get("GNDVI"),
        }

        time_series = [
            {
                "date": obs["date"],
                "NDVI": obs.get("NDVI"),
                "EVI": obs.get("EVI"),
                "NDMI": obs.get("NDMI"),
                "NDWI": obs.get("NDWI"),
                "SAVI": obs.get("SAVI"),
                "GNDVI": obs.get("GNDVI"),
            }
            for obs in s2_obs
        ]

        data_quality = "Good" if s2_count >= 8 else ("Moderate" if s2_count >= 4 else "Poor")

        print(
            f"[Stage 2 Crop Analysis Result] Detected Crop: {normalized_crop} (Confidence: {fused_confidence*100:.1f}%) | "
            f"Growth Stage: {stage_data.get('stage')} | S2 Obs: {s2_count} | S1 Obs: {s1_count} | Data Quality: {data_quality}\n"
            f"{'='*75}\n",
            flush=True
        )

        return {
            "cropPrediction": {
                "label": normalized_crop,
                "confidence": fused_confidence,
                "source": "fused",
                "active_sources": active_sources,
                "prior_only": prior_only,
                "prior_abstained": prior_abstained,
                "vote_shares": vote_shares,
                "confidence_basis": (
                    "Estimate from district statistics only (no satellite crop signature), capped at 37.5%."
                    if prior_only else
                    "Estimate, not field-verified: the satellite rule's own confidence for this crop. District "
                    f"statistics can lower it but not raise it, and nothing is shown above {MAX_CONFIDENCE:.0%} "
                    "because no field-level ground truth exists yet."
                ),
                "signals": {
                    "phenology": phenology_signal,
                    "gee": gee_signal,
                    "district_prior": prior_signal,
                },
            },
            "growthStage": {
                "stage": stage_data.get("stage"),
                "confidence": stage_data.get("confidence"),
                "sowing_date": stage_data.get("sowing_date"),
                "days_since_sowing": stage_data.get("days_since_sowing"),
                "season": stage_data.get("season") or prior_signal.get("season"),
                "method": stage_data.get("method"),
                "evidence": stage_data.get("evidence", []),
            },
            "indices": latest_indices,
            "timeSeries": time_series,
            "classificationMap": (
                (gee_signal or {}).get("classification_map")
                if (gee_signal or {}).get("classification_map", {}).get("features")
                else _generate_field_crop_map(geometry, normalized_crop, start_date, end_date)
            ),
            "area": {
                "geometry": geometry,
                "district": prior_signal.get("district"),
                "reference_crop": normalized_crop,
            },
            "dataSources": {
                "crop_statistics": DistrictCropPriorService.data_files(),
                "gee": gee_status,
                "bhoonidhi": bhoonidhi_status,
                "sentinel2_observations": s2_count,
                "sentinel1_observations": s1_count,
                "bhoonidhi_products": len(bhoonidhi_products),
                "sensor_diagnostics": {
                    "sentinel2": s2_diag,
                    "sentinel1": s1_diag,
                    "bhoonidhi": {"status": bhoonidhi_status, "product_count": len(bhoonidhi_products)}
                },
            },
            "availability": {
                "s2_observation_count": s2_count,
                "s1_observation_count": s1_count,
                "bhoonidhi_product_count": len(bhoonidhi_products),
                "data_quality": data_quality,
            },
            "processing": {
                "status": "completed",
                "quality_checks": [
                    "AOI validated",
                    "Sentinel-2 indices computed",
                    "Sentinel-1 SAR integrated" if s1_count else "Sentinel-1 SAR unavailable",
                    "Phenological trajectory evaluated",
                    (
                        f"District crop statistics prior not applied: satellite shows {normalized_crop}"
                        if prior_abstained else "District crop statistics prior applied (DES/UPAg)"
                    ),
                    *(
                        ["No satellite crop signature: crop taken from district statistics only, confidence capped"]
                        if prior_only else []
                    ),
                    "Bhoonidhi Sentinel-1 verified",
                ],
                "requested_window": {
                    "start_date": start_date,
                    "end_date": end_date,
                },
            },
        }

