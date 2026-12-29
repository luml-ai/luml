import type { Checkpoint, Rerun } from '@/metric-buckets/types'

export type CopiedBoundary = { x: number; rerun: Rerun }

// Plotly draws these in the chart and its image exports. The y domain spans just the
// plot, even on a log axis or when a histogram shares the exported figure.
export function checkpointMarks(
  color: string,
  [first, last]: [number, number],
  checkpoints: Checkpoint[] = [],
  copied?: CopiedBoundary,
) {
  const axes = { xref: 'x', yref: 'y domain' }
  const shapes: Record<string, unknown>[] = []
  const annotations: Record<string, unknown>[] = []

  function mark(x: number, history: boolean, hovertext: string) {
    if (x < first || x > last) return
    shapes.push({
      ...axes,
      type: 'line',
      x0: x,
      x1: x,
      y0: 0,
      y1: 1,
      line: { color, width: 1, dash: history ? '6px,4px' : '3px,3px' },
    })
    annotations.push({
      ...axes,
      x,
      y: 1,
      yanchor: 'bottom',
      showarrow: false,
      borderpad: 0,
      font: { color, size: history ? 17 : 14 },
      text: history ? '↺' : '⚐',
      hovertext,
    })
  }

  if (copied) {
    const { x, rerun } = copied
    if (x > first)
      shapes.push({
        ...axes,
        type: 'rect',
        x0: first,
        x1: Math.min(last, x),
        y0: 0,
        y1: 1,
        line: { width: 0 },
        fillcolor: color,
        opacity: 0.04,
        layer: 'below',
      })
    const step = rerun.step.toLocaleString('en-US')
    const name = (rerun.name || rerun.id)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
    mark(
      x,
      true,
      `Steps up to ${step} are copied from ${name}.<br>Later steps are this re-run's own.`,
    )
  }
  for (const { step, exists } of checkpoints)
    if (exists !== false) mark(step, false, `Checkpoint at step ${step.toLocaleString('en-US')}`)
  return { shapes, annotations }
}
