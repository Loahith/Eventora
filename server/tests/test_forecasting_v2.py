from datetime import date, timedelta


def _make_past_months(count):
    """Return `count` distinct past month dates in ascending chronological order."""
    anchor = date.today().replace(day=1)
    months = []
    for offset in range(count, 0, -1):
        year = anchor.year
        month = anchor.month - offset
        while month <= 0:
            month += 12
            year -= 1
        months.append(date(year, month, 10))
    return months


def test_forecasting_v2_rejects_attendee(client, attendee_headers):
    response = client.get(
        "/api/forecasting/v2/attendance",
        headers=attendee_headers,
    )
    assert response.status_code == 403


def test_forecasting_v2_empty_dataset(client, organizer_headers):
    response = client.get(
        "/api/forecasting/v2/attendance?months=3&buffer=0.15",
        headers=organizer_headers,
    )
    assert response.status_code == 200
    data = response.json()
    assert data["method"] == "insufficient_data"
    assert data["forecast"] == []
    assert data["history"] == []
    assert data["history_months"] == 0


def test_forecasting_v2_insufficient_data_two_months(client, db, organizer_headers):
    dates = _make_past_months(2)
    db["events"].insert_many(
        [
            {
                "name": f"Event {i}",
                "event_date": d.isoformat(),
                "attendee_count": 50 + i * 10,
                "status": "Completed",
            }
            for i, d in enumerate(dates)
        ]
    )

    response = client.get(
        "/api/forecasting/v2/attendance?months=3&buffer=0.15",
        headers=organizer_headers,
    )
    assert response.status_code == 200
    data = response.json()
    assert data["method"] == "insufficient_data"
    assert data["forecast"] == []
    assert data["history_months"] == 2
    assert len(data["history"]) == 2


def test_forecasting_v2_invalid_horizon_and_buffer(client, organizer_headers):
    assert client.get(
        "/api/forecasting/v2/attendance?months=0",
        headers=organizer_headers,
    ).status_code == 422

    assert client.get(
        "/api/forecasting/v2/attendance?months=25",
        headers=organizer_headers,
    ).status_code == 422

    assert client.get(
        "/api/forecasting/v2/attendance?buffer=-0.1",
        headers=organizer_headers,
    ).status_code == 422

    assert client.get(
        "/api/forecasting/v2/attendance?buffer=0.9",
        headers=organizer_headers,
    ).status_code == 422


def test_forecasting_v2_returns_holt_forecast_and_history(
    client, db, organizer_headers
):
    past_dates = _make_past_months(4)
    counts = [100, 120, 140, 160]

    db["events"].insert_many(
        [
            {
                "name": f"Past Event {idx}",
                "event_date": event_date.isoformat(),
                "attendee_count": count,
                "status": "Completed",
            }
            for idx, (event_date, count) in enumerate(zip(past_dates, counts))
        ]
    )

    response = client.get(
        "/api/forecasting/v2/attendance?months=4&buffer=0.2",
        headers=organizer_headers,
    )
    assert response.status_code == 200
    data = response.json()
    assert data["method"] == "holt_linear_smoothing"
    assert data["buffer"] == 0.2
    assert data["confidence_interval"] == "80%"
    assert len(data["history"]) == 4
    assert len(data["forecast"]) == 4

    # Historical months must be strictly ascending.
    history_months = [row["month"] for row in data["history"]]
    assert history_months == sorted(history_months)

    # Prediction interval and planning buffer consistency.
    for row in data["forecast"]:
        assert 0 <= row["low"] <= row["expected"] <= row["high"]
        assert row["plan_for"] == round(row["expected"] * 1.2) or abs(
            row["plan_for"] - round(row["expected"] * 1.2)
        ) <= 1


def test_forecasting_v1_still_works(client, db, organizer_headers):
    past_date = (date.today() - timedelta(days=20)).isoformat()
    db["events"].insert_one(
        {
            "name": "Past V1 Event",
            "event_type": "Conference",
            "event_date": past_date,
            "attendee_count": 150,
            "status": "Completed",
        }
    )

    response = client.get(
        "/api/forecasting/attendance?months=6",
        headers=organizer_headers,
    )
    assert response.status_code == 200
    data = response.json()
    assert data["historical_event_count"] == 1
    assert data["historical_attendance"] == 150
    assert "monthly_trend" in data
