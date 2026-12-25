"""Today's date where the runners are, not where the server is."""

import os
from datetime import date, datetime
from zoneinfo import ZoneInfo

TIMEZONE = ZoneInfo(os.environ.get("TIMEZONE", "America/Los_Angeles"))


def today() -> date:
    return datetime.now(TIMEZONE).date()
