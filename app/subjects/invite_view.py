"""The live invite links of a subject as the detail screen lists them."""

from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import Request

from app.core.db import Database
from app.subjects import invites
from app.subjects.access import SubjectAccess


def invite_rows(request: Request, access: SubjectAccess, db: Database) -> list[dict]:
    """Live invites with the role and the expiry date in the viewer's time zone."""
    zone = ZoneInfo(str(access.user["timezone"]))
    return [
        {
            "id": row["id"],
            "role": row["role"],
            "expires_on": datetime.fromisoformat(str(row["expires_at"])).astimezone(zone).date(),
        }
        for row in invites.list_live_invites(
            db,
            request.app.state.clock,
            int(access.subject["id"]),  # type: ignore[arg-type]
        )
    ]
