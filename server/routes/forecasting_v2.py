from collections import defaultdict
from datetime import date, datetime, timezone
from math import sqrt

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from routes.auth import get_current_user

router = APIRouter(prefix="/api/forecasting/v2", tags=["Forecasting v2"])


def require_planner(user: dict = Depends(get_current_user)) -> dict:
    if str(user.get("role", "")).strip().lower() not in {"admin", "organizer"}:
        raise HTTPException(status_code=403, detail="Not allowed.")
    return user


def _event_date(ev):
    v = ev.get("event_date") or ev.get("date")
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return None


def _holt(series, alpha=0.5, beta=0.3):
    """Holt linear smoothing: returns (level, trend, residual_std)."""
    level, trend = series[0], (series[-1] - series[0]) / max(len(series) - 1, 1)
    errs = []
    for x in series[1:]:
        pred = level + trend
        errs.append(x - pred)
        new_level = alpha * x + (1 - alpha) * (level + trend)
        trend = beta * (new_level - level) + (1 - beta) * trend
        level = new_level
    std = sqrt(sum(e * e for e in errs) / len(errs)) if errs else 0.0
    return level, trend, std


@router.get("/attendance")
def attendance_forecast(
    request: Request,
    months: int = Query(6, ge=1, le=12),
    buffer: float = Query(0.15, ge=0, le=0.5),
    _: dict = Depends(require_planner),
):
    db = request.app.state.db
    today = datetime.now(timezone.utc).date()
    monthly = defaultdict(int)
    for ev in db["events"].find({}):
        d = _event_date(ev)
        if not d or d >= today:
            continue
        if str(ev.get("status", "")).lower() in {"cancelled", "canceled"}:
            continue
        try:
            monthly[(d.year, d.month)] += max(0, int(float(ev.get("attendee_count") or 0)))
        except (TypeError, ValueError):
            pass

    keys = sorted(monthly)
    if len(keys) < 3:
        history = [
            {"month": f"{y}-{m:02d}", "attendance": monthly[(y, m)]}
            for y, m in keys
        ]
        return {
            "method": "insufficient_data",
            "history_months": len(keys),
            "buffer": buffer,
            "confidence_interval": "80%",
            "history": history,
            "forecast": [],
            "message": "Need at least 3 months of past events.",
        }

    series, history, cur = [], [], keys[0]
    while cur <= keys[-1]:
        value = monthly.get(cur, 0)
        series.append(value)
        history.append({"month": f"{cur[0]}-{cur[1]:02d}", "attendance": value})
        cur = (cur[0] + (cur[1] == 12), 1 if cur[1] == 12 else cur[1] + 1)

    level, trend, std = _holt(series)
    out, (fy, fm) = [], keys[-1]
    for h in range(1, months + 1):
        fm += 1
        if fm == 13:
            fy, fm = fy + 1, 1
        mid = max(0.0, level + h * trend)
        spread = 1.28 * std * sqrt(h)
        out.append({
            "month": f"{fy}-{fm:02d}",
            "expected": round(mid),
            "low": round(max(0.0, mid - spread)),
            "high": round(mid + spread),
            "plan_for": round(mid * (1 + buffer)),
        })
    return {
        "method": "holt_linear_smoothing",
        "history_months": len(series),
        "buffer": buffer,
        "confidence_interval": "80%",
        "history": history,
        "forecast": out,
    }
