# Crop identification check against official district statistics (Kharif 2026)

Generated 2026-11-20 by `backend/scripts/validate_crop_rules.py` (random seed 11).

## What was done

- **Spots:** 220 random cropland spots, about 10 per district.
  - Cropland comes from ESA WorldCereal 2021.
  - Each spot is a ~40 m square.
- **Satellite window:** 2026-05-01 to 2026-11-20, Sentinel-2 and Sentinel-1.
- **Decision:** each spot went through AgriSense's own crop decision:
  - season rules
  - the district crop prior
  - fusion
- **Comparison:** predicted % per district against the official % of reported crop area.
  - Official % is the DES/UPAg mean for 2022-23 to 2024-25.

**What this check is and is not**

- It checks whether each district's crop mix is right. It does not prove that any single field is right.
- The official shares cover only crops in the statistics. Fodder, vegetables and orchards are missing from them.
- With about 10 spots per district, one district's % can be off by roughly ±13 points by chance alone.

## State total

| Crop | Predicted % | Official % (Punjab) |
|---|---|---|
| Paddy | 82.3 | 88.7 |
| Cotton | 2.7 | 5.8 |
| Maize | 8.6 | 2.5 |
| Sugarcane | 4.1 | 2.5 |
| Other Crop | 0.0 | 0.5 |

## Per district (predicted % / official %)

| District | Spots | Paddy | Cotton | Maize | Sugarcane | Other Crop |
|---|---|---|---|---|---|---|
| Amritsar | 10 | 90 / 95.8 | 0 / 0.0 | 0 / 0.6 | 0 / 3.2 | 0 / 0.4 |
| Barnala | 10 | 100 / 98.1 | 0 / 1.3 | 0 / 0.0 | 0 / 0.2 | 0 / 0.4 |
| Bathinda | 10 | 80 / 76.8 | 20 / 21.4 | 0 / 0.1 | 0 / 0.0 | 0 / 1.6 |
| Faridkot | 10 | 100 / 98.8 | 0 / 1.1 | 0 / 0.0 | 0 / 0.0 | 0 / 0.1 |
| Fatehgarh Sahib | 10 | 100 / 97.2 | 0 / 0.0 | 0 / 0.2 | 0 / 2.6 | 0 / 0.0 |
| Fazilka | 10 | 70 / 57.4 | 20 / 39.8 | 0 / 0.1 | 0 / 0.5 | 0 / 2.3 |
| Ferozepur | 10 | 100 / 99.6 | 0 / 0.0 | 0 / 0.0 | 0 / 0.1 | 0 / 0.3 |
| Gurdaspur | 10 | 90 / 88.6 | 0 / 0.0 | 0 / 0.3 | 10 / 11.0 | 0 / 0.1 |
| Hoshiarpur | 10 | 50 / 52.6 | 0 / 0.0 | 20 / 29.1 | 30 / 17.0 | 0 / 1.4 |
| Jalandhar | 10 | 80 / 92.4 | 0 / 0.0 | 0 / 2.1 | 20 / 5.2 | 0 / 0.2 |
| Kapurthala | 10 | 100 / 96.2 | 0 / 0.0 | 0 / 0.8 | 0 / 3.0 | 0 / 0.0 |
| Ludhiana | 10 | 90 / 98.6 | 0 / 0.0 | 0 / 0.3 | 0 / 0.9 | 0 / 0.1 |
| Mansa | 10 | 100 / 76.6 | 0 / 22.2 | 0 / 0.1 | 0 / 0.0 | 0 / 1.1 |
| Moga | 10 | 100 / 99.7 | 0 / 0.1 | 0 / 0.1 | 0 / 0.0 | 0 / 0.1 |
| Pathankot | 10 | 30 / 71.1 | 0 / 0.0 | 60 / 16.2 | 10 / 9.3 | 0 / 3.4 |
| Patiala | 10 | 100 / 99.1 | 0 / 0.0 | 0 / 0.3 | 0 / 0.6 | 0 / 0.0 |
| Rupnagar | 10 | 40 / 64.2 | 0 / 0.0 | 60 / 31.7 | 0 / 3.8 | 0 / 0.3 |
| Sahibzada Ajit Singh Nagar | 10 | 60 / 86.0 | 0 / 0.0 | 30 / 10.0 | 10 / 3.6 | 0 / 0.3 |
| Sangrur | 10 | 90 / 98.8 | 0 / 0.5 | 0 / 0.1 | 0 / 0.5 | 0 / 0.1 |
| Shahid Bhagat Singh Nagar | 10 | 70 / 84.8 | 0 / 0.0 | 20 / 8.2 | 10 / 7.0 | 0 / 0.0 |
| Sri Muktsar Sahib | 10 | 70 / 87.6 | 20 / 12.0 | 0 / 0.0 | 0 / 0.1 | 0 / 0.3 |
| Tarn Taran | 10 | 100 / 99.3 | 0 / 0.0 | 0 / 0.1 | 0 / 0.3 | 0 / 0.3 |

## Agreement with official shares

Before = previous version (last 120 days, peak-month rules) on the same spots.

| Crop | Error before (pp) | Error now (pp) | Correlation before | Correlation now |
|---|---|---|---|---|
| Paddy | 12.2 | 9.7 | -0.00 | 0.77 |
| Cotton | 5.3 | 2.5 | -0.13 | 0.79 |
| Maize | 4.1 | 5.4 | 0.13 | 0.84 |
| Sugarcane | 3.1 | 2.5 | n/a (never predicted) | 0.87 |
| Other Crop | 3.4 | 0.6 | 0.02 | n/a (never predicted) |

Previous version, state total: Paddy 95.5%, Cotton 0.9%, Maize 0.5%, Sugarcane 0.0%, Other Crop 3.2%

Other predicted labels: {'Bare Soil': 5}
