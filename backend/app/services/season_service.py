import datetime
from typing import Any, Dict, Optional

from app.utils.analysis_window import crop_season_for

_CROPS = {
    "Kharif": "paddy, cotton, maize and sugarcane",
    "Rabi": "mainly wheat, plus mustard, potato and fodder",
}


class SeasonService:
    """The cropping season shown in the app header.

    It is the season the crop analysis covers on that date (see crop_season_for). July-October is
    Kharif; November-June is Rabi. In November-December a field whose Kharif crop is still standing
    (late paddy, sugarcane) still shows that crop.
    This used to ask OpenAI. Until 14 Dec 2026 November-December counted as Kharif, so December
    showed the harvested paddy instead of the young wheat.
    """

    @classmethod
    async def get_current_season(cls, for_date: Optional[str] = None) -> Dict[str, Any]:
        try:
            day = datetime.date.fromisoformat(for_date) if for_date else datetime.date.today()
        except ValueError:
            day = datetime.date.today()

        season, window_start, name = crop_season_for(day)
        short = name.replace(" Season", "")
        if season == "Kharif":
            description = (
                f"Crop analysis covers {short}: {window_start.strftime('%d %b %Y')} to today ({_CROPS[season]}). "
                f"Rabi {day.year}-{str(day.year + 1)[-2:]} analysis starts on 1 November, as wheat sowing begins.")
        elif day.month >= 11:
            description = (
                f"Crop analysis covers {short} ({_CROPS[season]}); wheat sowing has started. The window runs from "
                f"{window_start.strftime('%d %b %Y')}, so a Kharif crop still in the field, such as late paddy or "
                "sugarcane, is still recognised.")
        else:
            description = (
                f"Crop analysis covers {short}: {window_start.strftime('%d %b %Y')} to today ({_CROPS[season]}). "
                f"Kharif {day.year} analysis starts on 1 July.")
        return {
            "season_name": name,
            "season_type": season,
            "year": str(day.year),
            "description": description,
            "source": "crop_analysis_window",
            "window_start": window_start.isoformat(),
            "date": day.isoformat(),
        }
