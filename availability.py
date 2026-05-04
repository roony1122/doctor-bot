"""
Checks doctor availability against calendar.formstr.app busy list (Kind 31926).
Also publishes busy ranges after a bot-confirmed booking.
"""
import logging
from datetime import datetime, timedelta, timezone

from nostr_utils import fetch_events, make_event, publish_event, RELAYS

logger = logging.getLogger(__name__)

# IST = UTC+5:30
IST = timezone(timedelta(hours=5, minutes=30))
SLOT_DURATION_MINUTES = 60

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def next_date_for_day(day_name: str) -> datetime:
    today = datetime.now(IST)
    target = WEEKDAYS.index(day_name)
    days_ahead = (target - today.weekday()) % 7
    if days_ahead == 0:
        days_ahead = 7  # always pick the upcoming one, not today
    return today + timedelta(days=days_ahead)


def slot_to_unix(day_name: str, slot_str: str) -> tuple[int, int]:
    date = next_date_for_day(day_name)
    dt = datetime.strptime(
        f"{date.strftime('%Y-%m-%d')} {slot_str}", "%Y-%m-%d %I:%M %p"
    ).replace(tzinfo=IST)
    start = int(dt.timestamp())
    end = start + SLOT_DURATION_MINUTES * 60
    return start, end


def _overlaps(s1: int, e1: int, s2: int, e2: int) -> bool:
    return s1 < e2 and s2 < e1


def fetch_busy_blocks(pubkey, month_str):
    events = fetch_events({"kinds": [31926], "authors": [pubkey], "#d": [month_str]})
    blocks = []
    for event in events:
        for tag in event.get("tags", []):
            if tag[0] == "block" and len(tag) >= 3:
                try:
                    blocks.append((int(tag[1]), int(tag[2])))
                except ValueError:
                    pass
    return blocks


def filter_slots_by_calendar(day, slots, doctor_pubkey):
    """Remove slots that overlap with doctor's Nostr busy list."""
    date = next_date_for_day(day)
    month_str = date.strftime("%Y-%m")
    busy = fetch_busy_blocks(doctor_pubkey, month_str)

    if not busy:
        return slots

    available = []
    for slot in slots:
        start, end = slot_to_unix(day, slot)
        if not any(_overlaps(start, end, bs, be) for bs, be in busy):
            available.append(slot)

    return available


def publish_busy_range(privkey, day: str, slot: str):
    """After bot confirms a booking, add it to the Nostr busy list (Kind 31926)."""
    from coincurve import PrivateKey
    pubkey = privkey.public_key_xonly.format().hex()

    start, end = slot_to_unix(day, slot)
    month_str = datetime.utcfromtimestamp(start).strftime("%Y-%m")

    existing = fetch_busy_blocks(pubkey, month_str)
    existing.append((start, end))

    tags = [["d", month_str], ["t", month_str], ["t", "busy"]]
    for bs, be in existing:
        tags.append(["block", str(bs), str(be)])

    event = make_event(privkey, 31926, tags, "")
    publish_event(event, RELAYS)
    logger.info(f"Published busy range to Nostr: {day} {slot}")
