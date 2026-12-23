import pytest
import synth

from luml_express import forecasting
from luml_express.forecasting import ForecastingPipeline


def test_seasonal_monthly_detects_period_and_metrics() -> None:
    n = 48
    d = synth.dates(n, "MS")
    sales = synth.seasonal(n, seed=0, slope=2.0, amp=15.0)
    pipe = ForecastingPipeline.fit(
        {"date": d, "sales": sales}, "date", "sales", frequency="month"
    )

    P, D, Q, s = pipe.target_model.seasonal_order
    assert s == 12
    assert D == 1 or P > 0 or Q > 0  # some seasonal structure detected

    for key in ("MAE", "RMSE", "MAPE", "R2", "SC_SCORE"):
        assert key in pipe.test_metrics
    score = pipe.test_metrics["SC_SCORE"]
    assert score is not None and 0.0 <= score <= 1.0

    cfg = pipe.model_config()
    assert cfg["seasonal_period"] == 12
    assert cfg["frequency"] == "month"
    assert cfg["min_history"] == pipe.min_history
    assert "sales" in cfg["series"]

    series = pipe.chart["series"]["sales"]
    assert len(series["actuals"]) > 0
    assert len(series["test_fit"]) > 0


def test_exact_seasonal_trend_forecasts_with_twenty_months_of_history() -> None:
    rows = [{"date": date, "y": i + i % 3} for i, date in enumerate(synth.dates(48))]
    model = ForecastingPipeline.fit(rows, "date", "y", frequency="month")
    history = rows[-20:]
    forecast = model.predict(history, horizon=3)
    assert [row["predicted_y"] for row in forecast] == pytest.approx([48, 50, 52])
    lower = float(forecast[0]["predicted_y_lower"])
    upper = float(forecast[0]["predicted_y_upper"])
    assert lower <= 48 <= upper
    history[-12] = {**history[-12], "y": 46}
    assert model.predict(history, horizon=1)[0]["predicted_y"] == pytest.approx(58)


def test_short_series_disables_seasonality() -> None:
    n = 18  # fewer than two yearly cycles
    d = synth.dates(n, "MS")
    sales = synth.seasonal(n, seed=3, slope=1.0, amp=10.0)
    pipe = ForecastingPipeline.fit(
        {"date": d, "sales": sales}, "date", "sales", frequency="month"
    )

    assert pipe.target_model.seasonal_order == (0, 0, 0, 0)
    cfg_series = pipe.model_config()["series"]["sales"]
    assert cfg_series["seasonal_order"] == [0, 0, 0, 0]


def test_trending_nonseasonal_is_differenced_and_extrapolates() -> None:
    n = 60
    d = synth.dates(n, "MS")
    y = synth.trend(n, seed=1, slope=2.0, noise=1.0)
    pipe = ForecastingPipeline.fit(
        {"date": d, "y": y}, "date", "y", frequency="month"
    )

    order = pipe.target_model.order
    _, _, _, _ = pipe.target_model.seasonal_order
    D = pipe.target_model.seasonal_order[1]
    assert order[1] >= 1  # trend differencing selected by KPSS
    assert D == 0  # seasonal strength stays low for a pure trend
    assert pipe.target_model.trend in ("c", "n")

    history = synth.records(d, y=y)
    out = pipe.predict(history, horizon=6)
    forecasts = [float(r["predicted_y"]) for r in out]
    assert forecasts[-1] > forecasts[0]  # trend continues upward


def test_convergence_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(forecasting, "_search_orders", lambda *a, **k: None)
    n = 36
    d = synth.dates(n, "MS")
    y = synth.trend(n, seed=5, slope=1.5)
    pipe = ForecastingPipeline.fit(
        {"date": d, "y": y}, "date", "y", frequency="month"
    )

    p, _, q = pipe.target_model.order
    assert p == 0 and q == 0  # (0, d, 0) fallback
    assert pipe.chart["series"]["y"]["actuals"]
    assert "SC_SCORE" in pipe.test_metrics


def test_year_frequency_has_no_seasonality() -> None:
    n = 30
    d = synth.dates(n, "YS")
    y = synth.trend(n, seed=2, slope=1.0)
    pipe = ForecastingPipeline.fit(
        {"date": d, "y": y}, "date", "y", frequency="year"
    )

    assert pipe.model_config()["seasonal_period"] == 0
    assert pipe.target_model.seasonal_order == (0, 0, 0, 0)


def test_training_below_hard_floor_raises() -> None:
    n = 8
    d = synth.dates(n, "MS")
    y = synth.trend(n, seed=0)
    with pytest.raises(ValueError, match="at least 12"):
        ForecastingPipeline.fit({"date": d, "y": y}, "date", "y", frequency="month")


def test_rows_with_missing_target_are_dropped_below_floor() -> None:
    n = 14
    d = synth.dates(n, "MS")
    y = synth.trend(n, seed=0).tolist()
    for i in range(4):
        y[i] = None  # only 10 usable rows remain
    with pytest.raises(ValueError, match="at least 12"):
        ForecastingPipeline.fit({"date": d, "y": y}, "date", "y", frequency="month")


def test_aux_named_like_target_interval_columns_is_rejected() -> None:
    # predicted_<target>_lower/_upper would collide with predicted_<aux> for an
    # auxiliary literally named "<target>_lower"/"<target>_upper".
    n = 24
    d = synth.dates(n, "MS")
    y = synth.trend(n, seed=0)
    for clash in ("y_lower", "y_upper"):
        with pytest.raises(ValueError, match=clash):
            ForecastingPipeline.fit(
                {"date": d, "y": y, clash: y},
                "date",
                "y",
                aux_cols=[clash],
                frequency="month",
            )


def test_min_history_matches_formula() -> None:
    n = 48
    d = synth.dates(n, "MS")
    sales = synth.seasonal(n, seed=0)
    pipe = ForecastingPipeline.fit(
        {"date": d, "sales": sales}, "date", "sales", frequency="month"
    )
    p, dd, q = pipe.target_model.order
    P, D, Q, s = pipe.target_model.seasonal_order
    expected = dd + D * s + max(p + s * P, q + s * Q) + 1
    assert pipe.target_model.min_history == expected
    assert pipe.min_history >= pipe.target_model.min_history
