import random
import re
import string
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import aiomqtt
from db.models import MQTTClient, Streak, TapEvent, User
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from utils.utils import RfidServerTapPayload, parse_tap_response, get_leaderboard_placement

EASTERN = ZoneInfo("America/New_York")

STREAK_MULTIPLIERS = [
    (5, 3),
    (3, 2),
]


def _random_name() -> str:
    return "-".join(random.choices(string.ascii_uppercase, k=4))


def _has_full_name(user: User) -> bool:
    full_name = user.full_name
    return bool(full_name and full_name.strip() and full_name.strip().upper() != "NULL")


def _display_name(user: User) -> str:
    if user.full_name and _has_full_name(user):
        return user.full_name
    return user.name or _random_name()


async def _tap_special_message(db: AsyncSession, user: User, now: datetime) -> str:
    if "INVALID" in (user.royalties or []):
        return "INVALID"

    if _has_full_name(user) or not re.fullmatch(r"[A-Z](?:-[A-Z]){3}", user.name or ""):
        return "0"

    has_older_tap = await db.scalar(
        select(
            select(TapEvent.id)
            .where(
                TapEvent.user_uid == user.uid,
                TapEvent.tapped_at <= now - timedelta(weeks=2),
            )
            .exists()
        )
    )
    return "UNREGISTERED" if has_older_tap else "0"


def _get_today() -> date:
    """Today's date with a 3am rollover cutoff."""
    now = datetime.now(EASTERN)
    return (now - timedelta(hours=3)).date()


def _get_multiplier(streak_days: int) -> int:
    """Return the point multiplier based on current streak length."""
    for threshold, multiplier in STREAK_MULTIPLIERS:
        if streak_days >= threshold:
            return multiplier
    return 1


def _get_current_semester() -> int:
    """Return the current semester as an offset from the initial semester."""
    INITIAL_SEMESTER_START = date(2026, 1, 13)
    SEMESTER_LENGTH_DAYS = 120
    days_elapsed = (_get_today() - INITIAL_SEMESTER_START).days
    return max(0, days_elapsed // SEMESTER_LENGTH_DAYS)


# ─── Streak Logic ────────────────────────────────────────────────────────────


async def _get_active_streak(db: AsyncSession, user_uid: str) -> Streak | None:
    result = await db.execute(
        select(Streak).where(Streak.user_uid == user_uid, Streak.is_active == True)
    )
    return result.scalar_one_or_none()


async def _start_new_streak(db: AsyncSession, user: User, now: datetime) -> Streak:
    today = _get_today()
    streak = Streak(
        user_uid=user.uid,
        semester=_get_current_semester(),
        streak_start=today,
        last_tap_at=now,
        last_tap_day=today,
        streak_days=1,
        streak_points=1,
        is_active=True,
    )
    db.add(streak)
    return streak


def _end_streak(streak: Streak) -> None:
    streak.is_active = False


async def _process_streak(db: AsyncSession, user: User, now: datetime) -> Streak:
    """Handle all streak logic for a tap. Returns the active streak."""
    today = _get_today()
    streak = await _get_active_streak(db, user.uid)

    if streak is None:
        return await _start_new_streak(db, user, now)

    if streak.last_tap_day == today:
        return streak

    if streak.last_tap_day is not None:
        if (today - streak.last_tap_day).days == 1:
            streak.streak_days += 1
            streak.streak_points += _get_multiplier(streak.streak_days)
            streak.last_tap_at = now
            streak.last_tap_day = today
            return streak

    # Streak broken — archive and start fresh
    _end_streak(streak)
    return await _start_new_streak(db, user, now)


# ─── Handlers ────────────────────────────────────────────────────────────────


async def handle_register(
    client: aiomqtt.Client, payload: str, db: AsyncSession
) -> None:
    payload_arr = payload.strip().split("|")
    device_id = payload_arr[0]
    direction = bool(payload_arr[1])

    print(f"[REGISTER] Device ID: {device_id}")

    existing = await db.get(MQTTClient, device_id)
    if existing:
        await client.publish("event/register_response", "device_ID already in use")
        return

    db.add(MQTTClient(id=device_id, direction=direction))
    await db.commit()
    await client.publish("event/register_response", "success")


async def handle_tap(client: aiomqtt.Client, payload: str, db: AsyncSession) -> None:
    parsed = parse_tap_response(payload.strip().split("|"))
    if not parsed:
        return

    device = await db.get(MQTTClient, parsed.pico_id)
    if device is None:
        return

    user = await db.get(User, parsed.tag_id)
    now = datetime.now(EASTERN)

    # ─── Tap OUT ─────────────────────────────────────────────────────────
    if not device.direction:
        if user:
            user.inside = False
            await db.commit()
        return

    # ─── Tap IN: New User ────────────────────────────────────────────────
    if not user:
        user = User(
            uid=parsed.tag_id,
            name=_random_name(),
            inside=True,
            total_taps=1,
            semester_taps=1,
        )
        db.add(user)
        streak = await _start_new_streak(db, user, now)
        db.add(
            TapEvent(
                user_uid=user.uid,
                mqtt_reader_uid=parsed.pico_id,
                direction=True,
                tapped_at=now,
            )
        )
        await db.commit()

        placement = await get_leaderboard_placement(db,user.uid)

        await client.publish(
            "event/tapResponse",
            str(
                RfidServerTapPayload(
                    pico_id=parsed.pico_id,
                    tag_id=user.uid,
                    user_pref_name=_display_name(user),
                    points=user.semester_taps,
                    streak_score=streak.streak_days,
                    leaderboard_placement=placement,
                    special_message="Register your keyfob with Niranjan when he is available.",
                )
            ),
        )
        return

    # ─── Tap IN: Existing User ───────────────────────────────────────────
    streak = await _get_active_streak(db, user.uid)
    already_tapped_today = streak is not None and streak.last_tap_day == _get_today()

    streak = await _process_streak(db, user, now)

    if not already_tapped_today:
        user.total_taps += 1
        user.semester_taps += 1

    user.inside = True

    db.add(
        TapEvent(
            user_uid=user.uid,
            mqtt_reader_uid=parsed.pico_id,
            direction=True,
            tapped_at=now,
        )
    )
    await db.commit()

    placement = await get_leaderboard_placement(db,user.uid)

    await client.publish(
        "event/tapResponse",
        str(
            RfidServerTapPayload(
                pico_id=parsed.pico_id,
                tag_id=user.uid,
                user_pref_name=_display_name(user),
                points=user.semester_taps,
                streak_score=streak.streak_days if streak else 0,
                leaderboard_placement=placement,
                special_message=await _tap_special_message(db, user, now),
            )
        ),
    )


TOPIC_HANDLERS = {
    "event/register": handle_register,
    "event/tapIn": handle_tap,
}
