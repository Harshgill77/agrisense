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
  * November to January (season not yet visible): a Kharif crop still standing keeps the Kharif
    result; otherwise a crop greening up after the harvest dip is Wheat (early_rabi_signal), and a
    field where nothing has come up yet is left to the district statistics (sowing stage).
"""
from __future__ import annotations

from datetime import date
from statistics import median
from typing import Any, Dict, List, Optional

FLOOD_VH_DB = -23.0           # min VH 1 Jun-10 Aug below this = transplanting flood
FLOOD_NDWI = -0.12            # S2 fallback: NDWI on a low-vegetation date (NDVI < 0.4)
MIN_FLOOD_S1_OBS = 3
# Empty land: every Punjab crop passes this greenness at its peak (Kharif 2026: 310 of 320 random
# cropland spots; Rabi 2025-26: 105 of 110). Empty land with weeds or grass peaks around 0.3-0.5.
# Smooth bare soil can also read below the flood line on radar (-23 to -25 dB), which made an
# empty plot in Gill (Ludhiana, peak NDVI 0.48) look like flooded paddy.
EMPTY_LAND_NDVI = 0.50
# Clear standing water: most real paddy reads below this in June-July (196 of 237 flooded healthy spots).
# A low-greenness field with water this clear is a poor paddy crop or waterlogged land, not empty land.
STRONG_FLOOD_VH_DB = -26.0


def _empty_land(ndvi_max: float, season: str, evidence: Dict[str, Any]) -> Dict[str, Any]:
    return {"label": "Bare Soil", "confidence": 0.70, "source": "satellite_phenology",
            "reason": (f"No crop this {season}: greenness (NDVI) peaked at only {ndvi_max:.2f}, which fits empty or "
                       f"fallow land with weeds or grass. Every {season} crop in Punjab passes {EMPTY_LAND_NDVI:.2f} "
                       "at its peak (most pass 0.6)."),
            "evidence": {**evidence, "empty_land_test": f"peak NDVI < {EMPTY_LAND_NDVI} over the whole season"}}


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


# Early Rabi (November to January). Wheat is sown from late October to December, right after the
# Kharif harvest, so a whole Rabi season cannot be seen yet. Until 14 Dec 2026 the app kept showing
# the harvested paddy in December, while most Punjab fields already had wheat coming up.
HARVEST_DIP_NDVI = 0.30        # NDVI of a cut, ploughed or burnt field after the Kharif harvest
STANDING_KHARIF_NDVI = 0.45    # a Kharif crop still in the field (late paddy, sugarcane, unpicked cotton)
# A new Rabi crop has come up: NDVI at least 0.22 and at least 0.10 above the post-harvest low.
# 14 Dec 2026, 110 random cropland spots: burnt or ploughed fields read 0.03-0.15 after the harvest and
# young wheat 0.22-0.30 three weeks later. Weeds regrowing on a cut paddy field rise only ~0.06
# (0.17 -> 0.23 near Gill, Ludhiana), so the 0.10 rise keeps them out.
EARLY_RABI_GREEN_NDVI = 0.22
EARLY_RABI_RISE = 0.10


def kharif_crop_standing(s2_obs: List[Dict[str, Any]], year: int) -> bool:
    """True in November-December when the Kharif crop is still in the field.

    That is: no harvest dip since 1 October and the field is still green (late paddy, sugarcane,
    cotton not yet pulled out). Otherwise the Kharif crop is gone and the Rabi season has started.
    """
    after = [o for o in _between(s2_obs, date(year, 10, 1), date(year, 12, 31)) if o.get("NDVI") is not None]
    if not after:
        return True   # nothing seen since the Kharif season: keep the Kharif result
    if min(float(o["NDVI"]) for o in after) <= HARVEST_DIP_NDVI:
        return False
    return median(float(o["NDVI"]) for o in after[-2:]) >= STANDING_KHARIF_NDVI


def post_harvest_obs(s2_obs: List[Dict[str, Any]], start_year: int) -> List[Dict[str, Any]]:
    """Observations of the Rabi crop: from the lowest NDVI between 1 Oct and 31 Jan onward.

    That low point is the cut, ploughed or freshly sown field, so it also marks the sowing time.
    """
    obs = [o for o in s2_obs if _d(o["date"]) >= date(start_year, 10, 1) and o.get("NDVI") is not None]
    search = [i for i, o in enumerate(obs) if _d(o["date"]) <= date(start_year + 1, 1, 31)]
    if not search:
        return []
    low = min(search, key=lambda i: float(obs[i]["NDVI"]))
    return obs[low:]


def early_rabi_signal(s2_obs: List[Dict[str, Any]], start_year: int) -> Optional[Dict[str, Any]]:
    """Rabi crop in November-January, before its peak: a new crop greening up after the Kharif harvest.

    Returns None while nothing has come up yet (just sown or being prepared); the district crop
    statistics then give the likely crop (almost always wheat) with low confidence.
    """
    rabi = post_harvest_obs(s2_obs, start_year)
    if len(rabi) < 2:
        return None
    low = float(rabi[0]["NDVI"])
    now = float(median(float(o["NDVI"]) for o in rabi[-2:]))
    evidence = {"post_harvest_low_ndvi": round(low, 3), "post_harvest_low_date": rabi[0]["date"],
                "latest_ndvi": round(now, 3), "rabi_observations": len(rabi)}
    if now >= EARLY_RABI_GREEN_NDVI and now - low >= EARLY_RABI_RISE:
        confidence = 0.72 if now >= 0.40 else (0.62 if now >= 0.30 else 0.55)   # younger crop, less certain
        return {"label": "Wheat", "confidence": confidence, "source": "satellite_phenology",
                "reason": ("A new crop is coming up after the Kharif harvest (NDVI "
                           f"{low:.2f} -> {now:.2f}). In Punjab's Rabi season this is almost always wheat; "
                           "mustard, potato and fodder look the same this early."),
                "evidence": evidence}
    return None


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
    vh = [o["VH"] for o in _between(s1_obs, date(year, 6, 1), date(year, 8, 10)) if o.get("VH") is not None]
    # Clear water only counts with at least some canopy afterwards (peak >= 0.40): dry desert sand
    # also reads below -26 dB (Pokaran, Rajasthan: -26.8 dB with peak NDVI 0.29).
    strong_flood = len(vh) >= MIN_FLOOD_S1_OBS and min(vh) < STRONG_FLOOD_VH_DB and ndvi_max >= 0.40
    # By mid-September every Kharif crop has reached its peak, so a low peak means no crop,
    # unless the field clearly stood under water (smooth bare soil only reaches about -23 to -25 dB).
    if ndvi_max < EMPTY_LAND_NDVI and _d(crop_obs[-1]["date"]) >= date(year, 9, 15) and not strong_flood:
        return _empty_land(ndvi_max, "Kharif", evidence)
    if ndvi_max < 0.40:
        return None   # too sparse to call; the district prior decides with capped confidence

    # Transplanting flood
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
    # Wheat is well above this by mid-February; before that a late-sown crop may still be small.
    if ndvi_max < EMPTY_LAND_NDVI and _d(latest["date"]) >= date(start_year + 1, 2, 15):
        return _empty_land(ndvi_max, "Rabi", evidence)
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
