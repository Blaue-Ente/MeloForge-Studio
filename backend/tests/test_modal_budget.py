import time

import pytest

from app import modal_budget as mb


def test_server_names_from_addresses():
    assert mb.server_for("https://ws--acestep-15-acestep-serve.us-east.modal.run") == "acestep-15"
    assert mb.server_for("https://ws--ltx-video-api.us-east.modal.run") == "ltx-video"
    assert mb.server_for("https://ws--bggpt27b-server.us-east.modal.direct/v1") == "bggpt27b"
    assert mb.server_for("http://127.0.0.1:8001") is None


def test_lipsync_server_is_priced_like_atelier_prices_it():
    # Atelier's copy of this file records lip-sync jobs as "lipsync"; both apps must price them the same.
    assert mb.server_for("https://ws--lipsync-api.us-east.modal.run/v1/lipsync/generate") == "lipsync"
    assert mb.SERVERS["lipsync"] == (1.95, 180)
    assert mb.job_cost("lipsync", 240) == pytest.approx((240 + 180) / 3600 * 1.95, abs=1e-4)


def test_jobs_sharing_a_warm_gpu_are_not_counted_twice(monkeypatch):
    now = time.time()
    entries = [
        {"kind": "job", "server": "ltx-video", "month": mb._month(now), "start": now - 1000, "end": now - 900},
        {"kind": "job", "server": "ltx-video", "month": mb._month(now), "start": now - 850, "end": now - 750},
    ]
    total, _ = mb._cost(entries, mb._month(now), now)
    # one warm span: 1000 s -> 750 s ago plus 180 s idle = 430 s at $1.95/h
    assert total == pytest.approx(430 / 3600 * 1.95, abs=1e-3)


def test_start_refuses_a_job_over_the_monthly_limit(monkeypatch):
    monkeypatch.setenv("MODAL_MONTHLY_BUDGET_USD", "0.30")
    first = mb.start("acestep-15", 60, app="test")
    mb.finish(first)
    with pytest.raises(mb.BudgetExceeded):
        mb.start("acestep-15", 600, app="test")


def test_outside_spend_counts_and_is_replaced_not_added():
    mb.set_outside_spend(5)
    assert mb.set_outside_spend(12)["spent_usd"] == pytest.approx(12)
    assert mb.status()["remaining_usd"] == pytest.approx(mb.DEFAULT_LIMIT_USD - 12)


def test_a_job_left_open_for_hours_counts_only_its_estimate():
    now = time.time()
    entries = [{"kind": "job", "server": "acestep-15", "month": mb._month(now), "start": now - 5 * 3600, "end": None,
                "expected_seconds": 100}]
    total, _ = mb._cost(entries, mb._month(now), now)
    assert total == pytest.approx(400 / 3600 * 2.50, abs=1e-3)
