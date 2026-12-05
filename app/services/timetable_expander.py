import asyncio
from datetime import date, datetime, timedelta, timezone
import logging
from typing import Any
from zoneinfo import ZoneInfo

from app.core.database import DuplicateRecordError
from app.models.common import Session, WeeklyTimetable

logger = logging.getLogger(__name__)
EXPANSION_HORIZON_DAYS = 29


async def expand_timetables(database: Any, today: date | None = None) -> int:
    """Create missing, inactive sessions for each rule through the rolling horizon."""
    created = 0
    for data in await database.find_many("timetables"):
        timetable = WeeklyTimetable(**data)
        zone = ZoneInfo(timetable.timezone)
        local_today = today or datetime.now(zone).date()
        last_day = local_today + timedelta(days=EXPANSION_HORIZON_DAYS)
        if timetable.ends_on:
            last_day = min(last_day, timetable.ends_on)
        day = max(timetable.starts_on, local_today)
        holidays = set(timetable.holidays)
        existing_ids = {
            session["id"]
            for session in await database.find_many(
                "sessions", {"timetable_id": timetable.id}
            )
        }

        while day <= last_day:
            if day.weekday() in timetable.weekdays and day not in holidays:
                for period_number, period in enumerate(timetable.periods, start=1):
                    session_id = f"{timetable.id}:{day.isoformat()}:{period_number}"
                    if session_id in existing_ids:
                        continue
                    starts_at = datetime.combine(day, period.starts_at, tzinfo=zone)
                    ends_at = datetime.combine(day, period.ends_at, tzinfo=zone)
                    session = Session(
                        id=session_id,
                        timetable_id=timetable.id,
                        period_number=period_number,
                        subject_id=None,
                        teacher_id=(
                            timetable.owner_id
                            if timetable.owner_role == "teacher"
                            else None
                        ),
                        starts_at=starts_at.astimezone(timezone.utc),
                        ends_at=ends_at.astimezone(timezone.utc),
                        active=False,
                    )
                    try:
                        await database.insert("sessions", session.model_dump())
                    except DuplicateRecordError:
                        continue
                    existing_ids.add(session_id)
                    created += 1
            day += timedelta(days=1)
    return created


async def run_timetable_expander(database: Any, interval_seconds: int = 6 * 60 * 60) -> None:
    while True:
        try:
            created = await expand_timetables(database)
            if created:
                logger.info("Expanded %s recurring timetable sessions", created)
        except Exception:
            logger.exception("Timetable expansion failed")
        await asyncio.sleep(interval_seconds)
