import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.field import Field
from app.models.user import User
from app.services.analysis.crop_analysis_service import CropAnalysisService
from app.services.analysis.district_crop_prior_service import DistrictCropPriorService
from app.services.analysis.field_recommendation_service import build_field_recommendations
from app.services.analysis.moisture_analysis_service import MoistureAnalysisService
from app.services.season_service import SeasonService

router = APIRouter(prefix="/analysis", tags=["analysis"])
logger = logging.getLogger("agrisense.analysis.routes")


def _recommendations_for(result: dict, payload: dict, geometry) -> list:
    """3-4 recommended next steps from the crop step (sent as crop_context) and this moisture result."""
    ctx = payload.get("crop_context") or {}
    district = ctx.get("district")
    if not district:
        try:
            district = DistrictCropPriorService.lookup_district(geometry).get("district")
        except Exception:  # noqa: BLE001
            district = None

    def _num(value):
        try:
            return float(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    days = _num(ctx.get("days_since_sowing"))
    return build_field_recommendations(
        crop=result.get("crop") or payload.get("crop_prediction"),
        growth_stage=payload.get("growth_stage") or result.get("growthStage"),
        stress_level=result.get("stressLevel"),
        stress_score=result.get("stressScore"),
        indicators=result.get("indicators"),
        district=district,
        season=ctx.get("season"),
        crop_confidence=_num(ctx.get("confidence")),
        prior_only=bool(ctx.get("prior_only")),
        days_since_sowing=int(days) if days is not None else None,
        data_quality=result.get("dataQuality"),
    )


@router.get("/current-season")
async def get_current_season(date: str | None = None):
    """The season the crop analysis covers today (Jul-Dec Kharif, Jan-Jun Rabi), for the header chip."""
    return await SeasonService.get_current_season(for_date=date)



@router.post("/crop")
async def analyze_crop(
    payload: dict,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    field_id = payload.get("field_id")
    geometry = payload.get("geometry")
    if not field_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="field_id is required.")
    if not geometry:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="AOI geometry is required.")

    field = db.query(Field).filter(Field.field_id == field_id).first()
    if not field:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Field with ID {field_id} not found.")
    if field.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not have permission to analyze this field.")

    try:
        return await CropAnalysisService.analyze_field(
            geometry=geometry,
            start_date=payload.get("start_date"),
            end_date=payload.get("end_date"),
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/moisture")
async def analyze_moisture(
    payload: dict,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    field_id = payload.get("field_id")
    geometry = payload.get("geometry")
    crop_prediction = payload.get("crop_prediction")
    growth_stage = payload.get("growth_stage")

    if not field_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="field_id is required.")
    if not geometry:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="AOI geometry is required.")
    if not crop_prediction:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="crop_prediction is required.")

    field = db.query(Field).filter(Field.field_id == field_id).first()
    if not field:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Field with ID {field_id} not found.")
    if field.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not have permission to analyze this field.")

    try:
        result = await MoistureAnalysisService.analyze_field(
            geometry=geometry,
            crop_prediction=crop_prediction,
            growth_stage=growth_stage or "unknown",
            start_date=payload.get("start_date"),
            end_date=payload.get("end_date"),
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    # Last analysis step: add recommended next steps. Never let advice break the analysis result.
    try:
        result["recommendations"] = _recommendations_for(result, payload, geometry)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not build field recommendations: %s", exc)
        result["recommendations"] = []
    return result
