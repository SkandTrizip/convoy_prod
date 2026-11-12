"""Login OTPs are paid SMS to real phones behind an endpoint anyone can call, so one
number only gets so many (a pause between sends, a cap per hour and per day).

    export CALL_TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5433/convoy_calls_test
    .venv/bin/python -m pytest tests/test_otp_throttle.py -q
"""

import random
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from db.base import LoginOTP
from routers import auth as auth_router
from services import otp as otp_service
from tests.test_call_requests_api import api  # noqa: F401  (fixture is used by name)
from tests.test_call_requests import anyio_backend, needs_db, schema  # noqa: F401

pytestmark = [needs_db, pytest.mark.anyio]

class Time:
    def __init__(self):
        self.now = datetime(2026, 11, 12, 10, 0, 0)

    def __call__(self):
        return self.now

    def move(self, **delta):
        self.now += timedelta(**delta)


@pytest.fixture
def time(monkeypatch):
    t = Time()
    monkeypatch.setattr(otp_service, "_now", t)
    return t


@pytest.fixture
def texts(monkeypatch):
    """The SMS messages that would have gone out (nothing is ever really sent)."""
    sent = []
    monkeypatch.setattr(auth_router, "send_otp_sms", lambda mobile, otp: sent.append((mobile, otp)) or True)
    return sent


@pytest.fixture
def number():
    """A number of this test's own: the scratch database keeps its rows between tests."""
    return "9" + "".join(random.choice("0123456789") for _ in range(9))


async def send(api, mobile):
    return await api.post("/api/auth/send-otp", json={"mobile": mobile})


async def test_a_number_cannot_be_texted_again_straight_away(api, time, texts, number):
    assert (await send(api, number)).status_code == 200
    time.move(seconds=5)
    r = await send(api, number)
    assert r.status_code == 429
    assert "try again in 15 seconds" in r.json()["detail"]
    assert r.headers["retry-after"] == "15"
    assert len(texts) == 1, "the refused request must not send an SMS"


async def test_the_app_resend_button_still_works_after_its_24_second_wait(api, time, texts, number):
    assert (await send(api, number)).status_code == 200
    time.move(seconds=24)
    assert (await send(api, number)).status_code == 200
    assert len(texts) == 2


async def test_five_an_hour_and_then_it_waits_for_the_oldest_to_age_out(api, time, texts, number):
    for _ in range(5):
        assert (await send(api, number)).status_code == 200
        time.move(seconds=30)
    # 2.5 minutes in: the 6th is refused until the first one is an hour old.
    r = await send(api, number)
    assert r.status_code == 429
    assert r.headers["retry-after"] == str(3600 - 150)
    assert len(texts) == 5

    time.move(seconds=3600 - 150)
    assert (await send(api, number)).status_code == 200


async def test_ten_a_day_even_when_spread_over_several_hours(api, time, texts, number):
    for _ in range(10):
        assert (await send(api, number)).status_code == 200
        time.move(minutes=70)  # never trips the hourly cap
    # 11th within 24h of the 1st (10 x 70 min = 11h40m in)
    r = await send(api, number)
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) == 24 * 3600 - 10 * 70 * 60
    assert len(texts) == 10


async def test_the_limit_is_per_number_not_per_server(api, time, texts, number):
    other = "8" + number[1:]
    assert (await send(api, number)).status_code == 200
    assert (await send(api, other)).status_code == 200


@pytest.mark.parametrize("spelling", ["+91{n}", "91{n}", "+91 {n}"])
async def test_another_spelling_of_the_same_number_does_not_dodge_the_limit(api, time, texts, number, spelling):
    assert (await send(api, number)).status_code == 200
    assert (await send(api, spelling.format(n=number))).status_code == 429
    assert len(texts) == 1


async def test_the_qa_numbers_are_limited_too(api, time, texts):
    qa = "7999405125"
    async with api.factory() as session:  # a clean slate: other runs may have left rows
        from sqlalchemy import delete
        await session.execute(delete(LoginOTP).where(LoginOTP.mobile == qa))
        await session.commit()
    assert (await send(api, qa)).status_code == 200
    assert (await send(api, qa)).status_code == 429
    # Their login needs no SMS at all, so the limit costs them nothing.
    verified = await api.post("/api/auth/verify-otp", json={"mobile": qa, "otp": "1234"})
    assert verified.status_code == 200


async def test_the_latest_code_works_and_the_earlier_one_stops(api, time, texts, number):
    await send(api, number)
    time.move(seconds=30)
    await send(api, number)
    (_, first), (_, second) = texts
    if first == second:  # one in 10,000: make the test meaningful anyway
        pytest.skip("both codes happened to be equal")
    assert (await api.post("/api/auth/verify-otp", json={"mobile": number, "otp": first})).status_code == 400
    assert (await api.post("/api/auth/verify-otp", json={"mobile": number, "otp": second})).status_code == 200


async def test_a_used_code_cannot_be_replayed_through_an_older_one(api, time, texts, number):
    """Keeping the earlier rows for counting must not bring them back to life."""
    await send(api, number)
    time.move(seconds=30)
    await send(api, number)
    (_, first), (_, second) = texts
    if first == second:
        pytest.skip("both codes happened to be equal")
    assert (await api.post("/api/auth/verify-otp", json={"mobile": number, "otp": second})).status_code == 200
    assert (await api.post("/api/auth/verify-otp", json={"mobile": number, "otp": first})).status_code == 400


async def test_a_burst_of_parallel_requests_cannot_slip_past_together(api, time, texts, number):
    import asyncio

    results = await asyncio.gather(*[send(api, number) for _ in range(12)])
    assert sorted(r.status_code for r in results).count(200) == 1
    assert len(texts) == 1


async def test_rows_older_than_a_day_are_cleaned_up_on_the_next_send(api, time, texts, number):
    await send(api, number)
    time.move(days=2)
    await send(api, number)
    async with api.factory() as session:
        rows = (await session.execute(select(LoginOTP).where(LoginOTP.mobile == number))).scalars().all()
    assert len(rows) == 1
