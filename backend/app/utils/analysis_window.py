"""Validation for the stable Stage 1 -> Stage 3 analysis time window."""

from datetime import date, datetime, timedelta, timezone


class AnalysisWindowError(ValueError):
    pass


def resolve_analysis_window(start_date: str | None, end_date: str | None, default_days: int = 120) -> tuple[str, str]:
    """Return ISO calendar dates and reject ambiguous, future, or oversized queries."""
    today = datetime.now(timezone.utc).date()
    try:
        end = datetime.strptime(end_date, "%Y-%m-%d").date() if end_date else today
        start = datetime.strptime(start_date, "%Y-%m-%d").date() if start_date else end - timedelta(days=default_days)
    except ValueError as exc:
        raise AnalysisWindowError("Dates must use ISO format YYYY-MM-DD") from exc
    if end > today:
        raise AnalysisWindowError("end_date cannot be in the future")
    if start >= end:
        raise AnalysisWindowError("start_date must be before end_date")
    if (end - start).days > 366:
        raise AnalysisWindowError("analysis period cannot exceed 366 days")
    return start.isoformat(), end.isoformat()


def resolve_crop_season_window(start_date: str | None, end_date: str | None) -> tuple[str, str]:
    """Crop analysis window covering the whole current (or just finished) Punjab season.

    Explicit dates are honoured as-is. Without them the window runs to today and starts at:
      - 1 May this year when today is July-December (Kharif: cotton sown Apr-May, paddy transplanted
        mid-June, so June flooding and early green-up are inside the window). In November-December
        the same window also shows the Kharif harvest and the new Rabi crop, so the crop service can
        tell a standing Kharif crop from young wheat (see crop_season_for);
      - 15 October last year when today is January-June (Rabi: wheat sown Oct-Nov).
    """
    if start_date or end_date:
        return resolve_analysis_window(start_date, end_date)
    today = datetime.now(timezone.utc).date()
    _, start, _ = crop_season_for(today)
    return start.isoformat(), today.isoformat()


def crop_season_for(day: date) -> tuple[str, date, str]:
    """The season the default crop analysis covers on `day`: (season, window start, display name).

    July-October: Kharif of this year, window from 1 May.
    November-December: the Rabi season has started (wheat is sown from late October). The window
      still starts on 1 May; the crop service decides per field whether the Kharif crop is still
      standing (late paddy, sugarcane) or the field has moved on to the Rabi crop.
    January-June: the Rabi season that started last October, window from 15 October last year.
    The header season chip uses this too. Until 14 Dec 2026 November-December counted as Kharif, so
    December results showed the paddy that had already been harvested instead of the young wheat.
    """
    if 7 <= day.month <= 10:
        return "Kharif", date(day.year, 5, 1), f"Kharif Season {day.year}"
    if day.month >= 11:
        return "Rabi", date(day.year, 5, 1), f"Rabi Season {day.year}-{day.year + 1}"
    return "Rabi", date(day.year - 1, 10, 15), f"Rabi Season {day.year - 1}-{day.year}"
