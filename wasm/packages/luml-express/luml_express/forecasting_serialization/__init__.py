from __future__ import annotations

import json
import os
from html import escape
from importlib import metadata as importlib_metadata
from typing import Any

from fnnx.extras.builder import File, PyfuncBuilder, PyFuncSpec
from fnnx.extras.pydantic_models.manifest import JSON
from fnnx.extras.pydantic_models.meta import MetaEntry
from luml import ModelCardBuilder

import luml_express.forecasting as forecasting_module
from luml_express._artifacts import build_artifact
from luml_express._cards import CARD_CSS, performance_panel
from luml_express.constants import (
    FORECASTING_CHART_TAG,
    FORECASTING_METRICS_TAG,
    FORECASTING_PRODUCER,
    FORECASTING_TAG,
    REGISTRY_METRICS_TAG,
)
from luml_express.forecasting import ForecastingPipeline

_CDIR = os.path.dirname(__file__)
_PYFUNC_SPEC = PyFuncSpec(
    filepath=os.path.join(_CDIR, "_pyfunc.py"), class_name="ForecastingPyFunc"
)
_VERSION = importlib_metadata.version("luml-express")
_RUNTIME_PACKAGES = ("statsmodels", "scipy", "pandas", "numpy")

_OUTPUT_SCHEMA = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "type": "object",
    "properties": {"forecast": {"type": "array"}},
    "required": ["forecast"],
    "additionalProperties": False,
}


def _input_schema(has_known_future: bool) -> dict[str, Any]:
    properties: dict[str, dict[str, str]] = {
        "history": {"type": "array"},
        "horizon": {"type": "integer"},
    }
    if has_known_future:
        properties["future"] = {"type": "array"}
    return {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "type": "object",
        "properties": properties,
        "required": ["history", "horizon"],
    }


def _chart_without_future(chart: dict[str, Any]) -> dict[str, Any]:
    series = {
        col: {k: v for k, v in payload.items() if k != "future"}
        for col, payload in chart.get("series", {}).items()
    }
    return {"split_date": chart.get("split_date"), "series": series}


def _meta_entry(entry_id: str, tag: str, payload: dict[str, Any]) -> dict[str, Any]:
    return MetaEntry(
        id=entry_id,
        producer=FORECASTING_PRODUCER,
        producer_version=_VERSION,
        producer_tags=[tag],
        payload=payload,
    ).model_dump(exclude_none=True)


def _write_meta(
    f: File,
    metrics: dict[str, float | None],
    model_config: dict[str, Any],
    chart: dict[str, Any],
) -> None:
    entries = [
        _meta_entry(
            "forecasting_metrics",
            FORECASTING_METRICS_TAG,
            {"metrics": metrics, "model_config": model_config},
        ),
        _meta_entry("registry_metrics", REGISTRY_METRICS_TAG, {"metrics": metrics}),
        _meta_entry("forecasting_chart", FORECASTING_CHART_TAG, chart),
    ]
    f.create_file("meta.json", json.dumps(entries))


def _forecast_card(
    metrics: dict[str, float | None], config: dict[str, Any], chart: dict[str, Any]
) -> ModelCardBuilder:
    card = ModelCardBuilder("Model performance", custom_css=CARD_CSS)
    panel = performance_panel(
        {
            "MAE": "Mean Absolute Error",
            "RMSE": "Root Mean Squared Error",
            "MAPE": "Mean Absolute % Error",
            "R2": "R² Score",
        },
        metrics,
    )
    card.write_html(f'<main class="forecast">{panel}<aside><section>')
    card.write_heading("Model configuration", 2)
    summary = {
        "Frequency": config["frequency"],
        "Seasonal period": config["seasonal_period"] or "None",
        "Aggregation": "Sum" if config["aggregation"] == "sum" else "Average",
        "Minimum history": f"{config['min_history']} rows",
        "Known-future columns": ", ".join(config["known_future_cols"]) or "None",
    }
    card.write_html("<dl>")
    for label, value in summary.items():
        card.write_html(f"<div><dt>{label}</dt><dd>{escape(str(value))}</dd></div>")
    card.write_html(
        '</dl><div class="table"><table><thead><tr><th>Series</th>'
        "<th>Order (p, d, q)</th><th>Seasonal (P, D, Q)</th><th>Trend</th>"
        "</tr></thead><tbody>"
    )
    for name, spec in config["series"].items():
        seasonal = spec["seasonal_order"]
        period = f"{tuple(seasonal[:3])}·{seasonal[3]}" if seasonal[3] else "None"
        tag = '<span class="tag">target</span>' if name == config["target_col"] else ""
        card.write_html(
            f"<tr><td>{escape(name)}{tag}</td><td>{escape(str(tuple(spec['order'])))}</td>"
            f"<td>{escape(period)}</td><td>{escape(spec['trend'] or '—')}</td></tr>"
        )
    card.write_html("</tbody></table></div></section><section>")
    card.write_heading("Forecast", 2)
    split = chart["split_date"]
    for column, series in chart["series"].items():
        actual = {point["date"]: point["value"] for point in series["actuals"]}
        fit = {point["date"]: point for point in series.get("test_fit", [])}
        # Actuals are downsampled independently of the held-out predictions.
        dates = sorted(actual.keys() | fit.keys())
        lines = {
            "Train": [
                actual.get(date) if not split or date < split else None
                for date in dates
            ]
        }
        if split:
            lines["Test"] = [
                actual.get(date) if date >= split else None for date in dates
            ]
        for field, label in (
            ("value", "Test fit"),
            ("lower", "Lower"),
            ("upper", "Upper"),
        ):
            if any(field in point for point in fit.values()):
                lines[label] = [fit.get(date, {}).get(field) for date in dates]
        card.write_heading(column, 3).write_line_chart(dates, lines)
    return card.write_html("</section></aside></main>")


def serialize(pipeline: ForecastingPipeline) -> bytes:
    metrics = pipeline.test_metrics
    model_config = pipeline.model_config()
    chart = _chart_without_future(pipeline.chart)
    builder = PyfuncBuilder(
        pyfunc=_PYFUNC_SPEC,
        create_meta_callback=lambda f: _write_meta(f, metrics, model_config, chart),
    )

    builder.define_dtype("ext::in", _input_schema(bool(pipeline.known_future_cols)))
    builder.define_dtype("ext::out", _OUTPUT_SCHEMA)
    builder.add_input(JSON(name="in", content_type="JSON", dtype="ext::in"))
    builder.add_output(JSON(name="out", content_type="JSON", dtype="ext::out"))

    builder.set_extra_values({"pipeline": pipeline.to_dict()})
    builder.set_producer_info(
        name=FORECASTING_PRODUCER, version=_VERSION, tags=[FORECASTING_TAG]
    )

    builder.add_module(forecasting_module.__file__)
    builder.add_fnnx_runtime_dependency(core=True)
    for package in _RUNTIME_PACKAGES:
        builder.add_runtime_dependency(
            f"{package}=={importlib_metadata.version(package)}"
        )

    return build_artifact(builder, _forecast_card(metrics, model_config, chart))
