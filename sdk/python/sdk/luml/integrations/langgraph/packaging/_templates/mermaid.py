from luml.card import CardBuilder

_MERMAID_CSS = """
    html, body { overflow: hidden; }
    body {
        display: flex;
        justify-content: center;
        align-items: flex-start;
        min-height: 100vh;
        padding: 0;
    }
    .mermaid {
        max-width: 90vw;
        padding: 24px;
    }
    .mermaid, .mermaid div, .mermaid p { margin: 0; }
"""

_MERMAID_SCRIPT = """
<script src="https://cdn.jsdelivr.net/npm/mermaid@10/dist/mermaid.min.js"></script>
<script>
    mermaid.initialize({
        startOnLoad: true,
        themeCSS: `
            /* LangGraph's classDef rules mark node and cluster fills !important. */
            .node rect {
                fill: var(--card-surface) !important;
                stroke: var(--card-purple);
            }
            .node.last rect { fill: var(--card-border) !important; }
            .cluster rect {
                fill: var(--card-stripe) !important;
                stroke: var(--card-muted);
            }
            .label, .label span, .cluster span, p { color: var(--card-text); }
            .edgeLabel { background-color: var(--card-background); }
            .flowchart-link, .marker { stroke: var(--card-muted); }
            .marker { fill: var(--card-muted); }
        `
    });
</script>
"""


def create_mermaid_html(mermaid_code: str) -> str:
    card = CardBuilder(title="LangGraph", custom_css=_MERMAID_CSS)
    card.write_html(_MERMAID_SCRIPT)
    card.write_html(f'<div class="mermaid">\n{mermaid_code}\n</div>')
    return card.build()
