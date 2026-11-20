"""Season-long crop rules for Punjab (Kharif and Rabi).

These rules need the whole season in the analysis window (see resolve_crop_season_window):
Kharif from 1 May, Rabi from 15 October.

Kharif (calibrated on 100 random cropland spots, Kharif 2026, checked against DES/UPAg district shares):
  * Paddy is transplanted into standing water in June-July. Flooded fields show very low
    Sentinel-1 VH backscatter: the minimum VH between 1 Jun and 10 Aug is below -23 dB for
    paddy, and about -16 to -22 dB for cotton, maize and sugarcane.
    Without radar, Sentinel-2 NDWI on low-vegetation dates is the fallback.
  * Not flooded:
      - green already in June and still green in late Sep/Oct -> Sugarcane (planted Feb-Mar);
      - green into late Sep/Oct -> Cotton or Maize (cotton is sown Apr-May and picked Oct-Nov);
      - short season, harvested by late Sep -> Maize or Cotton.
    Cotton and Maize look alike from orbit, so these return a split vote ("distribution").
    Fusion multiplies it by the district crop shares (Fazilka -> Cotton, Hoshiarpur -> Maize).
    The small Paddy share covers direct-seeded rice, which is never flooded; in all-paddy districts
    such as Sangrur it wins.
Rabi:
  * Peak greenness from late December to mid April -> Wheat.
  * An early peak (before 20 Dec) that is already falling -> Other Crop (mustard, potato, peas).
"""
from __future__ import annotations

from datetime import date
from statistics import median
from typing import Any, Dict, List, Optional

FLOOD_VH_DB = -23.0           # min VH 1 Jun-10 Aug below this = transplanting flood
FLOOD_NDWI = -0.12            # S2 fallback: NDWI on a low-vegetation date (NDVI < 0.4)
MIN_FLOOD_S1_OBS = 3


def _d(value: str) -> date:
    return date.fromisoformat(str(value)[:10])


def _between(obs: List[Dict[str, Any]], start: date, end: date) -> List[Dict[str, Any]]:
    return [o for o in obs if start <= _d(o["date"]) <= end]


def _median_ndvi(obs: List[Dict[str, Any]], start: date, end: date) -> Optional[float]:
    vals = [o["NDVI"] for o in _between(obs, start, end) if o.get("NDVI") is not None]
    return round(float(median(vals)), 3) if vals else None


def covers_kharif(s2_obs: List[Dict[str, Any]], year: int) -> bool:
    """True if the series has observations in June and from mid-August on."""
    return bool(_between(s2_obs, date(year, 6, 1), date(year, 6, 30))) and bool(
        _between(s2_obs, date(year, 8, 15), date(year, 12, 31)))


def covers_rabi(s2_obs: List[Dict[str, Any]], start_year: int) -> bool:
    return bool(_between(s2_obs, date(start_year, 11, 15), date(start_year + 1, 1, 10))) and bool(
        _between(s2_obs, date(start_year + 1, 1, 10), date(start_year + 1, 6, 30)))


def kharif_signal(s2_obs: List[Dict[str, Any]], s1_obs: List[Dict[str, Any]], year: int) -> Optional[Dict[str, Any]]:
    crop_obs = _between(s2_obs, date(year, 6, 15), date(year, 12, 31))   # skip wheat still standing in May
    if not crop_obs:
        return None
    peak = max(crop_obs, key=lambda o: o["NDVI"])
    ndvi_max = float(peak["NDVI"])
    evidence: Dict[str, Any] = {"kharif_ndvi_max": round(ndvi_max, 3), "kharif_peak_date": peak["date"]}
    if ndvi_max < 0.25:
        return {"label": "Bare Soil", "confidence": 0.80, "source": "satellite_phenology",
                "reason": "No crop canopy this Kharif (NDVI stayed below 0.25 after mid-June).", "evidence": evidence}
    if ndvi_max < 0.40:
        return None   # too sparse to call; the district prior decides with capped confidence

    # Transplanting flood
    vh = [o["VH"] for o in _between(s1_obs, date(year, 6, 1), date(year, 8, 10)) if o.get("VH") is not None]
    if len(vh) >= MIN_FLOOD_S1_OBS:
        vh_min = min(vh)
        flooded = vh_min < FLOOD_VH_DB
        evidence.update({"flood_vh_min_db": round(vh_min, 2), "flood_test": f"Sentinel-1 VH min < {FLOOD_VH_DB} dB"})
        flood_conf = 0.88
    else:
        wet = [o["NDWI"] for o in _between(s2_obs, date(year, 6, 1), date(year, 8, 10))
               if o.get("NDVI", 1) < 0.4 and o.get("NDWI") is not None]
        flooded = bool(wet) and max(wet) >= FLOOD_NDWI
        evidence.update({"flood_ndwi_max": round(max(wet), 3) if wet else None,
                         "flood_test": f"Sentinel-2 NDWI >= {FLOOD_NDWI} on a low-vegetation date (no radar)"})
        flood_conf = 0.78

    if flooded:
        conf = flood_conf if ndvi_max >= 0.55 else 0.65
        return {"label": "Paddy", "confidence": conf, "source": "satellite_phenology",
                "reason": "Field was flooded at transplanting (June-August) and then built a dense canopy.",
                "evidence": evidence}

    ndvi_jun = _median_ndvi(s2_obs, date(year, 6, 1), date(year, 6, 30))
    ndvi_late_sep = _median_ndvi(s2_obs, date(year, 9, 20), date(year, 10, 10))
    ndvi_late = _median_ndvi(s2_obs, date(year, 10, 25), date(year, 11, 30))
    evidence.update({"ndvi_june": ndvi_jun, "ndvi_late_sep": ndvi_late_sep, "ndvi_late_oct_nov": ndvi_late})
    late_green = max(v for v in (ndvi_late_sep, ndvi_late, 0.0) if v is not None)

    if ndvi_jun is not None and ndvi_jun >= 0.45 and late_green >= 0.45:
        dist, reason = {"Sugarcane": 0.58, "Cotton": 0.2, "Maize": 0.2, "Paddy": 0.02}, \
            "Not flooded, already green in June and still green in autumn: a long-standing crop such as sugarcane."
    elif ndvi_late_sep is not None and ndvi_late_sep >= 0.45:
        dist, reason = {"Cotton": 0.45, "Maize": 0.35, "Sugarcane": 0.17, "Paddy": 0.03}, \
            "Not flooded and still green in late September/October: cotton-like long Kharif season."
    else:
        dist, reason = {"Maize": 0.45, "Cotton": 0.3, "Other Crop": 0.2, "Paddy": 0.05}, \
            "Not flooded, short season harvested by late September: maize-like."
    label = max(dist, key=dist.get)
    return {"label": label, "confidence": dist[label], "distribution": dist, "source": "satellite_phenology",
            "reason": reason + " Cotton and maize look alike from orbit; district statistics break the tie.",
            "evidence": evidence}


def rabi_signal(s2_obs: List[Dict[str, Any]], s1_obs: List[Dict[str, Any]], start_year: int) -> Optional[Dict[str, Any]]:
    crop_obs = _between(s2_obs, date(start_year, 11, 15), date(start_year + 1, 6, 30))  # skip paddy left in Oct
    if not crop_obs:
        return None
    peak = max(crop_obs, key=lambda o: o["NDVI"])
    ndvi_max, peak_date = float(peak["NDVI"]), _d(peak["date"])
    latest = crop_obs[-1]
    evidence = {"rabi_ndvi_max": round(ndvi_max, 3), "rabi_peak_date": peak["date"], "latest_ndvi": round(float(latest["NDVI"]), 3)}
    if ndvi_max < 0.40:
        return None
    if peak_date >= date(start_year, 12, 20) and ndvi_max >= 0.50:
        return {"label": "Wheat", "confidence": 0.85 if ndvi_max >= 0.6 else 0.72, "source": "satellite_phenology",
                "reason": "Rabi canopy peaking from late December to April, the wheat calendar.", "evidence": evidence}
    if float(latest["NDVI"]) < ndvi_max - 0.15:
        return {"label": "Other Crop", "confidence": 0.65, "source": "satellite_phenology",
                "reason": "Early Rabi peak (before 20 Dec) already declining: mustard, potato or peas, not wheat.",
                "evidence": evidence}
    return {"label": "Wheat", "confidence": 0.65, "source": "satellite_phenology",
            "reason": "Rabi canopy still building; wheat is the most likely crop at this stage.", "evidence": evidence}
