# AgriSense: project notes

AgriSense uses satellite images to identify crops and detect moisture stress for farm fields in Punjab.
It has a FastAPI backend (`backend/`) and a React 19 + Vite + Leaflet frontend (`frontend/`).
Satellite data comes from Google Earth Engine (GEE).

## Local setup on this Mac (not the one in README/start.md)

`README.md` and `start.md` describe Docker + PostgreSQL. **This machine runs neither.**
- Database: SQLite, set by `DATABASE_URL="sqlite:///./agrisense.db"` in `backend/.env`.
  The path is relative, so **always start the backend from inside `backend/`**.
  The real database is `backend/agrisense.db`; `./agrisense.db` in the project root is a stray copy.
- Python venv: `backend/.venv` (Python 3.13, python.org installer).

### Start (two Terminal tabs)

Tab 1, backend (port 8000):
```bash
cd /Users/harsh/Downloads/crop-main/backend
source .venv/bin/activate
python -m uvicorn app.main:app --port 8000 --reload --reload-dir app
```
`--reload-dir app` matters: `watchfiles` isn't installed, so without it uvicorn polls all ~4,800 `.py` files in `.venv` and burns 35–65% CPU.

Tab 2, frontend (port 5173):
```bash
cd /Users/harsh/Downloads/crop-main/frontend
npm run dev
```

Open http://localhost:5173. Vite listens on `localhost` only, so `127.0.0.1:5173` fails; that's expected.
To stop, press Ctrl+C in each tab. `.claude/launch.json` has `backend` and `frontend` entries for the preview tool.

## Google Earth Engine

- GEE is not started separately. The backend connects on startup.
- Project ID: `GEE_PROJECT_ID="disco-glass-443202-r6"` (noncommercial Community tier).
  `crop-main-514809` is NOT registered for Earth Engine, so don't switch back to it.
- Saved sign-in: `~/.config/earthengine/credentials`.
- If the backend log shows `Earth Engine initialization/connectivity failed`, sign in again:
  ```bash
  cd /Users/harsh/Downloads/crop-main/backend
  SSL_CERT_FILE=.venv/lib/python3.13/site-packages/certifi/cacert.pem .venv/bin/earthengine authenticate --force
  ```
  The `SSL_CERT_FILE` prefix avoids `CERTIFICATE_VERIFY_FAILED` with python.org Python.
  The permanent fix is running "Install Certificates.command" from the Python app folder.
- `GEE_CROP_TRAINING_ASSET` is still a placeholder, so the GEE Random Forest crop model is off.

## Secrets in `backend/.env`

`OPENAI_API_KEY`, `BHOONIDHI_USER_ID`, `BHOONIDHI_PASSWORD` and `JWT_SECRET` are set. **Never print their values.**
Without `OPENAI_API_KEY`, the frontend can't save fields. `AreaSelection.tsx` calls AI field verification first,
and the backend returns 503 without the key.

## How analysis works (short)

- Data: Sentinel-2 SR (SCL cloud mask; NDVI/EVI/NDMI/NDWI/NDRE/GNDVI/SAVI), Sentinel-1 GRD (VV, VH, VV/VH ratio), Landsat 8/9 LST.
  Moisture uses the last 120 days. **Crop analysis uses the whole season**
  (`resolve_crop_season_window` in `app/utils/analysis_window.py`): from 1 May for Jul–Dec (Kharif),
  from 15 Oct of the previous year for Jan–Jun (Rabi). This makes a crop run take about 55 s.
- **Crop** (`app/services/analysis/crop_analysis_service.py`): several sources each vote with a weight:
  - satellite phenology rules: 0.50 (main signal). With a season window,
    `app/services/crop/season_crop_rules.py` decides, after the generic water, bare-soil and tree checks:
    - **Kharif:** a field flooded at transplanting is **Paddy**. The test is Sentinel-1 VH below −23 dB between 1 Jun and 10 Aug,
      with Sentinel-2 NDWI as the fallback when radar is missing.
    - Not flooded: green from June into autumn is Sugarcane. Green into late Sep/Oct is Cotton or Maize,
      and a short season is Maize. These cases return a split vote (`distribution`).
    - **Rabi:** a peak from late Dec to Apr is Wheat. An early peak that is already falling is Other Crop.
      Rabi has not been validated yet.
    - Short custom windows fall back to the old peak-month rules.
  - GEE RF: 0.40 (off)
  - district crop prior: 0.30. This is the official crop share for the field's district and season,
    spread over crops by share (`app/services/analysis/district_crop_prior_service.py`).
    It is at most 0.30, so it can't outvote a single phenology label.
    When phenology returns a split vote (cotton vs maize), the prior acts as a **tie-break** instead:
    satellite share × district share (`_refine_with_prior`), so Fazilka → Cotton and Hoshiarpur → Maize.
    The prior then does not vote a second time. "Other Crop" gets an assumed 5% floor there,
    because fodder and vegetables are missing from the statistics.
  - CSV ground-truth overlap, CSV nearest, and the sklearn location model are **retired**: weight 0 and no longer called.
    They were built on the synthetic CSV.

  Confidence = winning votes ÷ total votes. Fewer than 2 clear Sentinel-2 images returns "Insufficient Data".
- **Season** for a season window comes from its middle date: Kharif or Rabi.
  For a custom window it comes from the NDVI peak month (Jun–Oct Kharif, Dec–Apr Rabi), else the window middle.
  The same season feeds the phenology rules, the prior and `growthStage.season`.
- **Validation** (`backend/scripts/validate_crop_rules.py`, report in `backend/data/validation/`):
  - 220 random cropland spots, 10 per district, Kharif 2026; each district's predicted crop % is compared with the official %.
  - Correlation across districts now vs before: Paddy 0.75 (was 0.00), Cotton 0.79 (was −0.13),
    Maize 0.84 (was 0.13), Sugarcane 0.87 (never predicted before).
  - The old version called 95.5% of spots Paddy.
  - The rules were tuned on a separate 100-spot set (seed 7); validation used seed 11.
  - This checks each district's crop mix, not individual fields.
- **Crop statistics** (`backend/data/README_punjab_crop_data.md`) are all real, sourced numbers:
  - `punjab_crop_area_2014_2025.csv`: district × season × crop area, production and yield for 2014-15 to 2024-25,
    from DES APY (data.desagri.gov.in) and UPAg (DA&FW).
  - `punjab_crop_priors.json`: derived shares and trends.
  - `punjab_districts.geojson`: geoBoundaries 2021, 22 districts. Malerkotla is merged into Sangrur.
  - Rebuild with `backend/scripts/punjab_crop_stats/`.
  - Not covered: potato, vegetables, fruits, fodder, and the basmati split.
- **Moisture stress** (`app/services/moisture/moisture_stress_service.py`, `moisture_config.py`): a 0–100 score.
  - Weights: NDMI 0.40, VCI 0.30, NDWI 0.15, SAR 0.15.
  - With LST: NDMI 0.30, VCI 0.20, NDWI 0.15, SAR 0.15, LST 0.20.
  - Missing inputs are dropped and the remaining weights rescaled.
  - Classes: <20 No, 20–40 Low, 40–60 Moderate, 60–80 High, ≥80 Severe.
- **AI**: OpenAI `gpt-4o-mini` checks that a drawn field is farmland and looks up the sowing season.
- Explainer diagram (private artifact): https://claude.ai/artifact/UmN8JgoVgjV2hUih9jhDh3

## Known issues (found, not fixed)

- `backend/data/punjab_gee_5000_advanced_records.csv` is **synthetic demo data** (5,000 rows, 103 crop classes).
  It is kept, but crop analysis **no longer uses it**: it was replaced by the district crop prior in Nov 2026.
  `GroundTruthService` and `local_crop_classifier.py` still read it, but only tests and scripts call them.
  There is still no real field-level accuracy number.
- The sklearn location model (lon, lat, season → crop) scores ~98% on its own training data but 0–3% on held-out data.
  In other words, it has no predictive power, which is why it was retired.
- Growth stage is driven by days since sowing, not NDVI. With the season window, November paddy now shows "Harvest",
  but the estimated sowing date is the May low point after wheat (e.g. 11 May), not the June transplanting date.
- Maize is over-predicted in the Shivalik foothill districts (Pathankot, Rupnagar, Mohali: 30–60% vs 10–32% official).
  Short-season fodder and other crops look like maize there.
- Sugarcane is over-predicted in Hoshiarpur and Jalandhar, where orchards and poplar look like sugarcane.
- If phenology returns no label (fewer than 3 observations, or max NDVI below 0.40 with no other rule matching),
  the district prior alone decides the crop. Since 16 Nov 2026 its confidence is capped:
  share × 0.30 ÷ (0.30 + 0.50), so at most 0.375 (Barnala Kharif paddy: 0.98 becomes 0.37).
  The response then sets `cropPrediction.prior_only: true` and adds a quality-check note.
- Since 20 Nov 2026 the prior abstains when the leading satellite label is Bare Soil, Water or Non-Crop.
  The response then sets `cropPrediction.prior_abstained: true` and a quality-check note.
  As with any single-source vote, the fused confidence is then 1.0, whatever the rule's own confidence (0.88–0.95).
- Harvested or bare fields score as moisture-stressed.
- (Fixed 20 Nov 2026) The old Cotton rule never fired because the Paddy rule matched first.
  Season rules now separate them by transplanting flood.

## Testing tips

- Registration rejects `.test` email domains. Use something like `@agrisense-demo.com` for test users.
- A known-good test field (~3.8 ha farmland between Sangrur and Barnala) has polygon corners
  `[75.650,30.2450] [75.652,30.2450] [75.652,30.2468] [75.650,30.2468]`.
- `POST /api/analysis/crop` needs `field_id` + `geometry`. `POST /api/analysis/moisture` also needs `crop_prediction` and `growth_stage`.
- A full crop + moisture run takes a few minutes and needs internet.
