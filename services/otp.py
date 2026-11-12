import math
import random
from datetime import datetime, timedelta

from sqlalchemy import delete, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from config import (
    OTP_EXPIRY_MINUTES,
    OTP_MAX_PER_DAY,
    OTP_MAX_PER_HOUR,
    OTP_RESEND_COOLDOWN_SECONDS,
)
from db.base import LoginOTP

# --- Hardcoded QA/testing OTPs -----------------------------------------
# These numbers always use TEST_OTP, in every environment. Remove before
# these numbers are ever used by real users.
TEST_OTP = "1234"
TEST_MOBILE_NUMBERS = {"9876543210", "7408681257", "7999405125"}


def _normalize_mobile(mobile: str) -> str:
    """Strip non-digits and a leading '91' country code, e.g. '+919876543210' -> '9876543210'."""
    digits = "".join(c for c in mobile if c.isdigit())
    if len(digits) == 12 and digits.startswith("91"):
        return digits[2:]
    return digits


def _is_test_mobile(mobile: str) -> bool:
    return _normalize_mobile(mobile) in TEST_MOBILE_NUMBERS


def generate_otp(mobile: str | None = None) -> str:
    """Generate a 4-digit OTP. Whitelisted test numbers always get TEST_OTP."""
    if mobile and _is_test_mobile(mobile):
        return TEST_OTP
    return f"{random.randint(0, 9999):04d}"


def _now() -> datetime:
    return datetime.utcnow()


def _spellings(mobile: str) -> set[str]:
    """Every way the same number can reach us ('9876543210', '919876543210', '+919876543210').

    OTP rows are stored under the mobile exactly as typed, so a limit that only
    looked at one spelling could be walked around by changing the format.
    """
    number = _normalize_mobile(mobile)
    return {mobile, number, f"91{number}", f"+91{number}"}


async def seconds_until_otp_allowed(session: AsyncSession, mobile: str) -> int:
    """0 when an OTP may be sent to this number now, otherwise how long to wait.

    Limits per number: a short pause between two sends, a cap per hour and a cap
    per day. It counts the OTP rows `store_otp` keeps for a day, so it needs no
    table of its own.

    Takes a lock on the number that is held until the caller commits (which
    `store_otp` does), so a burst of parallel requests is counted one by one
    instead of all passing the check together.
    """
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
        {"key": f"login-otp:{_normalize_mobile(mobile)}"},
    )
    now = _now()
    sent = (
        await session.execute(
            select(LoginOTP.created_at)
            .where(LoginOTP.mobile.in_(_spellings(mobile)), LoginOTP.created_at > now - timedelta(days=1))
            .order_by(LoginOTP.created_at.desc())
        )
    ).scalars().all()

    def until(when: datetime) -> int:
        """Whole seconds from now to `when`; 0 if that has already passed."""
        return max(0, math.ceil((when - now).total_seconds()))

    waits = [0]
    if sent:
        waits.append(until(sent[0] + timedelta(seconds=OTP_RESEND_COOLDOWN_SECONDS)))
    last_hour = [t for t in sent if t > now - timedelta(hours=1)]
    if len(last_hour) >= OTP_MAX_PER_HOUR:
        # Allowed again once the send that fills the quota leaves the hour.
        waits.append(until(last_hour[OTP_MAX_PER_HOUR - 1] + timedelta(hours=1)))
    if len(sent) >= OTP_MAX_PER_DAY:
        waits.append(until(sent[OTP_MAX_PER_DAY - 1] + timedelta(days=1)))
    return max(waits)


async def store_otp(session: AsyncSession, mobile: str, otp: str) -> LoginOTP:
    """Persist OTP until expiry; invalidate any previous unverified OTPs for this mobile.

    Earlier OTPs are expired rather than deleted: they are the record of how many
    were sent (see `seconds_until_otp_allowed`) and are removed after a day.
    """
    now = _now()
    expires_at = now + timedelta(minutes=OTP_EXPIRY_MINUTES)

    await session.execute(
        update(LoginOTP)
        .where(
            LoginOTP.mobile == mobile,
            LoginOTP.verified.is_(False),
            LoginOTP.expires_at > now,
        )
        .values(expires_at=now)
    )
    await session.execute(
        delete(LoginOTP).where(
            LoginOTP.mobile.in_(_spellings(mobile)),
            LoginOTP.created_at < now - timedelta(days=1),
        )
    )

    record = LoginOTP(
        mobile=mobile,
        otp=otp,
        created_at=now,
        expires_at=expires_at,
        verified=False,
    )
    session.add(record)
    await session.commit()
    await session.refresh(record)
    return record


async def verify_stored_otp(session: AsyncSession, mobile: str, otp: str) -> bool:
    """Validate OTP against the latest unexpired record for the mobile.

    Whitelisted test numbers always accept TEST_OTP, bypassing the DB
    lookup entirely (no prior send-otp call required).
    """
    if _is_test_mobile(mobile) and otp == TEST_OTP:
        return True

    now = _now()
    result = await session.execute(
        select(LoginOTP)
        .where(
            LoginOTP.mobile == mobile,
            LoginOTP.verified.is_(False),
            LoginOTP.expires_at > now,
        )
        .order_by(LoginOTP.created_at.desc())
        .limit(1)
    )
    record = result.scalar_one_or_none()
    if not record:
        return False
    if record.otp != otp:
        return False

    record.verified = True
    await session.commit()
    return True
