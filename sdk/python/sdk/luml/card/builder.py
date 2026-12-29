import base64
import io
import math
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from luml.card.templates import (
    get_default_css,
    get_html_template,
    image_container,
    plot_container,
    plotly_container,
    table_container,
)


class CardBuilder:
    def __init__(self, title: str = "Card", custom_css: str | None = None) -> None:
        self.title = title
        self.custom_css = custom_css
        self._sections: list[str] = []
        self._has_plotly = False

    def write(self, content: Any) -> "CardBuilder":  # noqa: ANN401
        """Write content to the card. Automatically detects content type."""
        if isinstance(content, str):
            self._write_text(content)
        elif self._is_matplotlib_figure(content):
            self._write_matplotlib(content)
        elif self._is_plotly_figure(content):
            self._write_plotly(content)
        elif self._is_dataframe(content):
            self._write_dataframe(content)
        elif self._is_pil_image(content):
            self._write_pil_image(content)
        elif isinstance(content, Path | bytes):
            self._write_image(content)
        else:
            self._write_text(str(content))
        return self

    def write_heading(self, text: str, level: int = 1) -> "CardBuilder":
        level = max(1, min(6, level))
        self._sections.append(f"<h{level}>{self._escape_html(text)}</h{level}>")
        return self

    def write_paragraph(self, text: str) -> "CardBuilder":
        self._sections.append(f"<p>{self._escape_html(text)}</p>")
        return self

    def write_markdown(self, markdown: str) -> "CardBuilder":
        html = self._markdown_to_html(markdown)
        self._sections.append(html)
        return self

    def write_html(self, html: str) -> "CardBuilder":
        self._sections.append(html)
        return self

    def write_divider(self) -> "CardBuilder":
        self._sections.append("<hr>")
        return self

    def write_bar_chart(self, values: Mapping[str, float]) -> "CardBuilder":
        if not values or not all(math.isfinite(v) for v in values.values()):
            raise ValueError("A bar chart needs finite values")
        low = min(0, min(values.values()))
        high = max(0, max(values.values()))
        scale = 360 / (high - low or 1)
        zero = 180 - low * scale
        rows = []
        for index, (label, value) in enumerate(values.items()):
            name = self._escape_html(label)
            short = name if len(label) <= 20 else self._escape_html(label[:19]) + "…"
            x = zero + min(0, value) * scale
            width = abs(value) * scale
            rows.append(
                f'<g transform="translate(0 {index * 32})">'
                f"<title>{name} ({value:.4g})</title>"
                f'<text x="0" y="21">{short}</text>'
                f'<rect x="{x:.2f}" y="7" width="{width:.2f}" height="18" '
                'rx="3" fill="var(--card-accent)"/>'
                f'<text x="636" y="21" text-anchor="end">{value:.4g}</text></g>'
            )
        return self.write_html(
            f'<svg viewBox="0 0 640 {len(rows) * 32}" width="640" '
            f'fill="var(--card-text)">{"".join(rows)}</svg>'
        )

    def write_line_chart(
        self, labels: Sequence[str], series: Mapping[str, Sequence[float | None]]
    ) -> "CardBuilder":
        """Plot aligned series on a shared scale. None leaves a gap in a line."""
        if any(len(row) != len(labels) for row in series.values()):
            raise ValueError("Each series must have one value per label")
        values = [v for row in series.values() for v in row if v is not None]
        if not values or not all(math.isfinite(v) for v in values):
            raise ValueError("A line chart needs finite values")
        low, high = min(values), max(values)
        colors = ("accent", "teal", "orange", "purple", "code")
        lines = []
        legend = []
        for index, (name, row) in enumerate(series.items()):
            color = f"var(--card-{colors[index % len(colors)]})"
            path = []
            start = True
            for position, value in enumerate(row):
                if value is None:
                    start = True
                    continue
                x = 80 + 540 * position / (len(labels) - 1) if len(labels) > 1 else 350
                y = 16 + 200 * (high - value) / (high - low) if high > low else 116
                # A round cap on a zero-length segment shows isolated samples.
                point = f"{x:.2f},{y:.2f}"
                path.append(f"M{point}h0" if start else f"L{point}")
                start = False
            label = self._escape_html(name)
            lines.append(
                f'<path d="{" ".join(path)}" stroke="{color}" fill="none" '
                f'stroke-width="3" stroke-linecap="round"><title>{label}</title></path>'
            )
            legend.append(f'<span style="color:{color}">● {label}</span>')

        ticks = [f'<text x="80" y="240">{self._escape_html(labels[0])}</text>']
        if len(labels) > 1:
            ticks.append(
                f'<text x="620" y="240" text-anchor="end">'
                f"{self._escape_html(labels[-1])}</text>"
            )
        ticks.append(
            f'<text x="72" y="{21 if high > low else 121}" '
            f'text-anchor="end">{high:.4g}</text>'
        )
        if high > low:
            ticks.append(f'<text x="72" y="221" text-anchor="end">{low:.4g}</text>')
        return self.write_html(
            '<div class="plot-container">'
            '<svg viewBox="0 0 640 248" width="640" fill="var(--card-muted)">'
            '<polyline points="80,16 80,216 620,216" fill="none" '
            'stroke="var(--card-border)"/>'
            f"{''.join(ticks)}{''.join(lines)}</svg>"
            f"<div>{' · '.join(legend)}</div></div>"
        )

    def build(self) -> str:
        plotly_script = ""
        if self._has_plotly:
            cdn_url = getattr(
                self, "_plotly_cdn_url", "https://cdn.plot.ly/plotly-2.27.0.min.js"
            )
            plotly_script = (
                f'    <script src="{cdn_url}" crossorigin="anonymous"></script>\n'
            )

        css = get_default_css()
        if self.custom_css:
            css += f"\n{self.custom_css}"

        return get_html_template(
            title=self._escape_html(self.title),
            plotly_script=plotly_script,
            css=css,
            body="".join(self._sections),
        )

    def _write_text(self, text: str) -> None:
        if any(
            text.strip().startswith(marker) for marker in ["#", "-", "*", ">", "```"]
        ):
            self.write_markdown(text)
        else:
            self._sections.append(f"<div>{self._escape_html(text)}</div>")

    def _write_matplotlib(self, fig: Any) -> None:  # noqa: ANN401
        buf = io.BytesIO()
        fig.savefig(buf, format="png", bbox_inches="tight", dpi=150)
        buf.seek(0)
        img_base64 = base64.b64encode(buf.read()).decode("utf-8")
        self._sections.append(plot_container(img_base64))
        buf.close()

    def _write_plotly(self, fig: Any) -> None:  # noqa: ANN401
        try:
            import plotly.io as pio
        except ImportError as e:
            msg = "plotly is required for plotly figures. Install with: pip install plotly"  # noqa: E501
            raise ImportError(msg) from e

        self._has_plotly = True
        if not hasattr(self, "_plotly_cdn_url"):
            try:
                from plotly.offline import (
                    get_plotlyjs_version,
                )

                self._plotly_cdn_url = (
                    f"https://cdn.plot.ly/plotly-{get_plotlyjs_version()}.min.js"
                )
            except Exception:
                self._plotly_cdn_url = "https://cdn.plot.ly/plotly-2.27.0.min.js"

        html = pio.to_html(fig, include_plotlyjs=False, div_id=None, full_html=False)
        self._sections.append(plotly_container(html))

    def _write_dataframe(self, df: Any) -> None:  # noqa: ANN401
        html = df.to_html(
            classes="dataframe-table",
            border=0,
            index=True,
            escape=True,
            max_rows=100,
            max_cols=20,
        )
        self._sections.append(table_container(html))

    def _write_pil_image(self, img: Any) -> None:  # noqa: ANN401
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        buf.seek(0)
        img_base64 = base64.b64encode(buf.read()).decode("utf-8")
        self._sections.append(image_container(img_base64, "png"))
        buf.close()

    def _write_image(self, content: Path | bytes) -> None:
        if isinstance(content, Path):
            with open(content, "rb") as f:
                img_bytes = f.read()
        else:
            img_bytes = content

        img_format = self._detect_image_format(img_bytes)
        img_base64 = base64.b64encode(img_bytes).decode("utf-8")
        self._sections.append(image_container(img_base64, img_format))

    @staticmethod
    def _is_matplotlib_figure(obj: Any) -> bool:  # noqa: ANN401
        try:
            from matplotlib.figure import Figure

            return isinstance(obj, Figure)
        except ImportError:
            return False

    @staticmethod
    def _is_plotly_figure(obj: Any) -> bool:  # noqa: ANN401
        try:
            from plotly.graph_objs import Figure

            return isinstance(obj, Figure)
        except ImportError:
            return False

    @staticmethod
    def _is_dataframe(obj: Any) -> bool:  # noqa: ANN401
        try:
            from pandas import DataFrame

            return isinstance(obj, DataFrame)
        except ImportError:
            return False

    @staticmethod
    def _is_pil_image(obj: Any) -> bool:  # noqa: ANN401
        try:
            from PIL import Image

            return isinstance(obj, Image.Image)
        except ImportError:
            return False

    @staticmethod
    def _detect_image_format(img_bytes: bytes) -> str:
        if img_bytes.startswith(b"\x89PNG"):
            return "png"
        if img_bytes.startswith(b"\xff\xd8\xff"):
            return "jpeg"
        if img_bytes.startswith(b"GIF87a") or img_bytes.startswith(b"GIF89a"):
            return "gif"
        if img_bytes.startswith(b"RIFF") and b"WEBP" in img_bytes[:12]:
            return "webp"
        return "png"

    @staticmethod
    def _escape_html(text: str) -> str:
        return (
            text.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
            .replace("'", "&#x27;")
        )

    @staticmethod
    def _markdown_to_html(markdown: str) -> str:  # noqa: C901
        html_lines = []
        in_code_block = False
        code_block_lines: list[str] = []
        in_list = False

        for line in markdown.split("\n"):
            if line.strip().startswith("```"):
                if in_code_block:
                    code = "\n".join(code_block_lines)
                    html_lines.append(
                        f"<pre><code>{CardBuilder._escape_html(code)}</code></pre>"
                    )
                    code_block_lines = []
                    in_code_block = False
                else:
                    in_code_block = True
                continue

            if in_code_block:
                code_block_lines.append(line)
                continue

            if line.strip().startswith("#"):
                stripped = line.strip()
                level = 0
                for char in stripped:
                    if char == "#":
                        level += 1
                    else:
                        break
                level = min(level, 6)
                text = stripped[level:].strip()

                if in_list:
                    html_lines.append("</ul>")
                    in_list = False
                html_lines.append(
                    f"<h{level}>{CardBuilder._escape_html(text)}</h{level}>"
                )
                continue

            if line.strip().startswith(("- ", "* ", "+ ")):
                if not in_list:
                    html_lines.append("<ul>")
                    in_list = True
                text = line.strip()[2:]
                text = CardBuilder._process_inline_markdown(text)
                html_lines.append(f"<li>{text}</li>")
                continue
            if in_list:
                html_lines.append("</ul>")
                in_list = False

            if line.strip():
                processed = CardBuilder._process_inline_markdown(line)
                html_lines.append(f"<p>{processed}</p>")
            else:
                html_lines.append("<br>")

        if in_list:
            html_lines.append("</ul>")

        return "\n".join(html_lines)

    @staticmethod
    def _process_inline_markdown(text: str) -> str:
        text = CardBuilder._escape_html(text)

        def safe_link(m: re.Match) -> str:
            link_text = m.group(1)
            url = m.group(2)
            if not re.match(r"^(https?://|mailto:|/|\.\.?/)", url):
                url = "#"
            return f'<a href="{CardBuilder._escape_html(url)}">{link_text}</a>'

        text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", safe_link, text)
        text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
        text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
        return re.sub(r"\*([^*]+)\*", r"<em>\1</em>", text)
