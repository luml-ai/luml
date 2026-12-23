from collections.abc import Mapping
from html import escape
from math import isfinite
from pathlib import Path

from luml import ModelCardBuilder

CARD_CSS = Path(__file__).with_suffix(".css").read_text(encoding="utf-8")


def _metric_value(label: str, value: float | None) -> str:
    text = "—" if value is None or not isfinite(value) else f"{value:.4g}"
    return f"<span>{label}<b>{text}</b></span>"


def performance_panel(
    labels: dict[str, str],
    test: Mapping[str, float | None],
    train: Mapping[str, float | None] | None = None,
) -> str:
    score = test["SC_SCORE"]
    valid = score is not None and isfinite(score)
    value = f"{score:.0%}" if valid else "—"
    display = f"<b>{value}</b>"
    if train is not None:
        progress = max(0, min(100, (score or 0) * 100)) if valid else 0
        display = (
            '<div class="gauge"><svg viewBox="0 0 240 120" aria-hidden="true" '
            'fill="none" stroke-width="28">'
            '<path d="M14 120a106 106 0 0 1 212 0" stroke="var(--border)"/>'
            '<path d="M14 120a106 106 0 0 1 212 0" stroke="var(--primary)" '
            f'pathLength="100" stroke-dasharray="{progress:.0f} 100"/></svg>{display}</div>'
        )
    metrics = []
    for key, title in labels.items():
        values = _metric_value("Eval", test[key])
        if train is not None:
            values += _metric_value("Training", train[key])
        metrics.append(
            f'<article class="metric"><h3>{escape(title)}</h3>'
            f'<div class="values">{values}</div></article>'
        )
    return (
        "<section><h2>Model performance</h2>"
        f'<div class="score">{display}Total score</div>'
        f'<div class="metrics">{"".join(metrics)}</div></section>'
    )


def tabular_card(
    labels: dict[str, str],
    test: Mapping[str, float | None],
    train: Mapping[str, float | None],
    importances: list[dict[str, str | float]],
) -> ModelCardBuilder:
    card = ModelCardBuilder("Model performance", custom_css=CARD_CSS)
    card.write_html("<main>" + performance_panel(labels, test, train))
    top = importances[:5]
    if top:
        title = "Top 1 feature" if len(top) == 1 else f"Top {len(top)} features"
        card.write_html(f"<aside><section><h2>{title}</h2><ol>")
        for index, item in enumerate(top, 1):
            name = escape(str(item["feature_name"]))
            weight = float(item["scaled_importance"])
            card.write_html(f"<li><span>{index}.</span>{name}<b>{weight:.0%}</b></li>")
        card.write_html("</ol></section></aside>")
    return card.write_html("</main>")
