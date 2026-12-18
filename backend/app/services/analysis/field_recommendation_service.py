"""Turn a finished field analysis into 3-4 recommended next steps.

Input is the whole analysis situation: crop and growth stage (crop step), water-stress level, score and
indicators (moisture step), district, season, crop confidence and today's date. Output is a short,
ranked list of actions, each with the evidence that triggered it.

The advice is general Punjab practice (Punjab Agricultural University package-of-practices style):
timing, irrigation, residue management, scouting. It never names pesticides or doses; for spraying it
points farmers to PAU or the local agriculture officer.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

PRIORITY_RANK = {"high": 3, "medium": 2, "low": 1}
MAX_STEPS = 4
MIN_STEPS = 3

SUBMOUNTAIN_DISTRICTS = {"Gurdaspur", "Pathankot", "Hoshiarpur", "Rupnagar",
                         "Shahid Bhagat Singh Nagar", "Sahibzada Ajit Singh Nagar"}
KHARIF_CROPS = {"Paddy", "Cotton", "Maize"}
ACTIVE_STAGES_EXCLUDED = {"Harvest", "Fallow / Bare", "Inundated", "Stable Vegetation", "Unknown", "N/A", ""}
HIGH_STRESS = {"High Stress", "Severe Stress"}


def _step(key: str, title: str, detail: str, why: str, priority: str, category: str, timing: str) -> Dict[str, Any]:
    return {"id": key, "title": title, "detail": detail, "why": why, "priority": priority,
            "category": category, "timing": timing}


def build_field_recommendations(
    *,
    crop: Optional[str],
    growth_stage: Optional[str],
    stress_level: Optional[str],
    stress_score: Optional[float],
    indicators: Optional[Dict[str, Any]] = None,
    district: Optional[str] = None,
    season: Optional[str] = None,
    crop_confidence: Optional[float] = None,
    prior_only: bool = False,
    days_since_sowing: Optional[int] = None,
    data_quality: Optional[str] = None,
    today: Optional[date] = None,
) -> List[Dict[str, Any]]:
    today = today or date.today()
    month = today.month
    crop = (crop or "Unknown").strip()
    stage = (growth_stage or "Unknown").strip()
    indicators = indicators or {}
    ndvi = indicators.get("ndvi")
    ndmi = indicators.get("ndmi")
    level = stress_level or "Unknown"
    score = float(stress_score or 0.0)

    is_crop = crop not in ("Bare Soil", "Water", "Non-Crop", "Unknown", "Insufficient Data")
    harvested = is_crop and (stage in ("Harvest", "Maturity") or (ndvi is not None and ndvi < 0.30))
    active = is_crop and not harvested and stage not in ACTIVE_STAGES_EXCLUDED
    place = f" in {district}" if district else ""
    stress_why = f"Water stress {score:.0f}/100 ({level})" + (f", leaf moisture NDMI {ndmi:.2f}" if ndmi is not None else "")
    crop_why = f"{crop}, stage: {stage}" + (f", greenness NDVI {ndvi:.2f}" if ndvi is not None else "")

    steps: List[Dict[str, Any]] = []
    add = steps.append

    # --- Field is not cropland / crop unclear --------------------------------------------------
    if crop in ("Water", "Non-Crop"):
        add(_step("check_boundary", "Check the field boundary",
                  "This area looks like water or trees, not a crop field. Redraw the boundary so it covers only the crop.",
                  f"Satellite class: {crop}", "high", "data", "Now"))
    if is_crop and (prior_only or (crop_confidence is not None and crop_confidence < 0.6) or crop == "Other Crop"):
        conf_txt = f"{crop_confidence:.0%}" if crop_confidence is not None else "low"
        add(_step("confirm_crop", "Confirm the crop on the ground",
                  "The satellite signal was not clear enough to be sure of the crop. Check the field, and re-run the "
                  "analysis in about a week when new clear images arrive (every ~5 days).",
                  f"Crop: {crop}, confidence {conf_txt}", "medium", "data", "This week"))

    # --- Water ------------------------------------------------------------------------------------
    if active and level in HIGH_STRESS:
        if crop == "Paddy":
            add(_step("irrigate_now", "Irrigate the paddy now",
                      "Leaf moisture is low for a growing paddy crop. Bring water back into the field within 1-2 days.",
                      stress_why, "high", "water", "Within 1-2 days"))
        else:
            add(_step("irrigate_now", "Irrigate within 2-3 days",
                      "Leaf moisture is low for a growing crop. Irrigate soon, in the evening or early morning to lose less water.",
                      stress_why, "high", "water", "Within 2-3 days"))
    elif active and level == "Moderate Stress":
        add(_step("check_moisture", "Check soil moisture and plan irrigation",
                  "Take soil from 10-15 cm deep and squeeze it. If it does not hold together, irrigate this week.",
                  stress_why, "medium", "water", "This week"))
    elif active and crop == "Paddy" and stage in ("Seedling", "Tillering", "Germination"):
        add(_step("save_water", "Save water: irrigate 2 days after the water soaks in",
                  "Paddy does not need standing water all the time. Re-flood 2 days after the ponded water has soaked "
                  "in; this saves water without losing yield.",
                  stress_why + ", no stress now", "medium", "water", "Ongoing"))
    if harvested and level in HIGH_STRESS | {"Moderate Stress"}:
        add(_step("ignore_stress", "Ignore the stress score until the next crop",
                  "The field is harvested, so the dry reading comes from bare soil, not from a thirsty crop.",
                  crop_why, "low", "data", "Now"))

    # --- Crop and season specific -------------------------------------------------------------------
    if harvested and crop in KHARIF_CROPS and month in (9, 10, 11, 12):
        if crop == "Paddy":
            add(_step("no_burning", "Don't burn the paddy straw",
                      "Burning is banned and kills soil life. Mix the straw into the soil, or sow wheat straight into it "
                      "with a Happy Seeder or Super Seeder.",
                      crop_why, "high", "soil", "Before wheat sowing"))
        if crop == "Cotton":
            add(_step("clear_cotton_sticks", "Clear cotton sticks after the last picking",
                      "Unopened bolls left on the sticks carry pink bollworm into next season. Remove or destroy them.",
                      crop_why, "high", "protection", "After last picking"))
        if month in (10, 11) and today <= date(today.year, 11, 15):
            add(_step("sow_wheat", "Sow wheat before mid-November",
                      "Late October to mid-November is the timely wheat sowing window in Punjab. Give a pre-sowing "
                      "irrigation (rauni) first if the soil is dry.",
                      f"Kharif {crop.lower()} harvested; today {today.isoformat()}", "high", "crop", "By 15 November"))
        elif month in (11, 12):
            add(_step("sow_wheat", "Sow wheat now and use a late-sown variety",
                      "The timely window ended around 15 November and each week of delay lowers yield. Choose a "
                      "late-sown wheat variety recommended by PAU.",
                      f"Kharif {crop.lower()} harvested; today {today.isoformat()}", "high", "crop", "As soon as possible"))
    if crop == "Paddy" and active:
        if stage in ("Tillering", "Seedling") and month in (7, 8, 9):
            add(_step("scout_paddy", "Walk the field weekly for stem borer and leaf folder",
                      "Look for dead central shoots and folded, scraped leaves. Spray only if PAU's damage threshold is crossed.",
                      crop_why, "medium", "protection", "Weekly"))
        if stage in ("Flowering", "Grain Filling"):
            add(_step("paddy_grain_water", "Keep soil moist through grain filling",
                      "Water stress now reduces grain weight. Stop irrigating about two weeks before harvest.",
                      crop_why, "medium", "water", "Until 2 weeks before harvest"))
    if crop == "Wheat":
        if active and days_since_sowing is not None and days_since_sowing <= 30:
            add(_step("wheat_first_irrigation", "Give the first irrigation about 3 weeks after sowing",
                      "Crown roots form around 21 days after sowing; water at this time sets up the yield.",
                      f"Wheat sown about {days_since_sowing} days ago", "medium", "water", "Day 20-25 after sowing"))
        if active and month in (12, 1, 2, 3) and district in SUBMOUNTAIN_DISTRICTS:
            add(_step("yellow_rust", "Check for yellow rust every week",
                      "Look for yellow, powder-like stripes on the leaves. If you see them, contact the agriculture officer "
                      "or PAU helpline before spraying.",
                      f"Wheat{place}, a yellow-rust-prone sub-mountain district", "high", "protection", "Weekly till March"))
        if active and stage == "Grain Filling":
            add(_step("terminal_heat", "Give a light irrigation before a hot spell",
                      "Heat during grain filling shrivels wheat grain; a light irrigation cools the crop.",
                      crop_why, "medium", "water", "When heat is forecast"))
        if harvested and month in (4, 5, 6):
            add(_step("wheat_straw", "Don't burn the wheat straw",
                      "Collect it as fodder (toori) or mix it into the soil before the Kharif crop.",
                      crop_why, "high", "soil", "After harvest"))
    if crop == "Cotton" and active and month in (6, 7, 8, 9, 10):
        add(_step("scout_cotton", "Check for whitefly and pink bollworm every week",
                  "Look under the leaves for whitefly and open a few green bolls for pink bollworm larvae. Spray only on "
                  "PAU advice when the threshold is crossed.",
                  f"Cotton{place}, stage: {stage}", "high", "protection", "Weekly"))
    if crop == "Maize":
        if active and month in (6, 7, 8, 9):
            add(_step("fall_armyworm", "Check the leaf whorl for fall armyworm",
                      "Look for ragged holes and sawdust-like droppings in the central leaves.",
                      crop_why, "medium", "protection", "Weekly"))
        if harvested:
            add(_step("dry_maize", "Dry the grain well before storing",
                      "Damp maize grain gets fungus in storage. Sun-dry it until the grain cracks cleanly between the teeth.",
                      crop_why, "medium", "crop", "After harvest"))
    if crop == "Sugarcane":
        if month in (8, 9):
            add(_step("prop_cane", "Tie the canes to stop lodging",
                      "Monsoon winds flatten tall cane. Tie the canes of neighbouring rows together.",
                      crop_why, "medium", "crop", "August-September"))
        if month in (11, 12, 1, 2, 3, 4):
            add(_step("cane_trash", "Harvest on the mill schedule and keep the trash as mulch",
                      "Spread the leaves between rows instead of burning them; they hold moisture for the ratoon crop.",
                      crop_why, "medium", "soil", "Harvest season"))
    if crop == "Bare Soil":
        if month in (10, 11, 12):
            add(_step("plan_rabi", "Prepare the field for wheat",
                      "The field is bare. Level it, give a pre-sowing irrigation if dry, and sow wheat as early as possible.",
                      "Satellite shows bare soil", "high", "crop", "Now"))
        else:
            add(_step("plan_next_crop", "Plan the next crop",
                      "The field is bare. Prepare it and decide the next crop with the season in mind.",
                      "Satellite shows bare soil", "medium", "crop", "This month"))

    # Between crops is the right time for a soil test.
    if harvested or crop == "Bare Soil":
        add(_step("soil_test", "Get a soil test before sowing the next crop",
                  "A free Soil Health Card test shows how much fertiliser the field needs; extra urea and DAP waste money.",
                  "Field is between crops", "low", "soil", "Before sowing"))

    # --- Data quality ------------------------------------------------------------------------------
    if data_quality == "Poor":
        add(_step("rerun_clear", "Re-run the analysis after a few clear days",
                  "Clouds hid most satellite images, so this result is uncertain.",
                  "Data quality: Poor", "medium", "data", "In 5-7 days"))

    # --- Fillers so there are always at least three useful steps --------------------------------------
    fillers = [
        _step("soil_test", "Get a soil test before the next sowing",
              "A free Soil Health Card test shows how much fertiliser the field needs; extra urea and DAP waste money.",
              "Recommended every season", "low", "soil", "Before sowing"),
        _step("weekly_walk", "Walk the field once a week",
              "Check a few spots for pests, disease and dry patches; early problems are cheaper to fix.",
              crop_why, "low", "protection", "Weekly"),
        _step("rerun_tracking", "Re-run this analysis in 1-2 weeks",
              "New satellite images arrive every few days; a second run shows whether stress is rising or falling.",
              stress_why, "low", "data", "In 1-2 weeks"),
    ]

    seen, ranked = set(), []
    for item in sorted(enumerate(steps), key=lambda pair: (-PRIORITY_RANK[pair[1]["priority"]], pair[0])):
        if item[1]["id"] not in seen:
            seen.add(item[1]["id"])
            ranked.append(item[1])
    for filler in fillers:
        if len(ranked) >= MIN_STEPS:
            break
        if filler["id"] not in seen:
            seen.add(filler["id"])
            ranked.append(filler)
    ranked = ranked[:MAX_STEPS]
    for number, item in enumerate(ranked, start=1):
        item["step"] = number
    return ranked
