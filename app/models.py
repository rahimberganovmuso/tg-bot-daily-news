from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass
class ReportMessage:
    n: int
    date: datetime
    text: str
    link: str
    local_time: str
