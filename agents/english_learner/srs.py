"""Simplified SM-2 spaced repetition."""
from datetime import timedelta

import local_time


MIN_EASE = 1.3
MAX_EASE = 3.0


def next_schedule(ease: float, interval_days: int, correct: bool) -> tuple[float, int, str]:
    """Return (new_ease, new_interval_days, next_review_iso) in local TZ."""
    if correct:
        new_ease = min(MAX_EASE, ease + 0.1)
        if interval_days < 1:
            new_interval = 1
        elif interval_days == 1:
            new_interval = 3
        else:
            new_interval = max(1, round(interval_days * ease))
    else:
        new_ease = max(MIN_EASE, ease - 0.2)
        new_interval = 1

    next_review = (local_time.today() + timedelta(days=new_interval)).isoformat()
    return new_ease, new_interval, next_review
