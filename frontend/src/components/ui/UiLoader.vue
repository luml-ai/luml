<template>
  <canvas ref="canvas" width="480" height="480" aria-hidden="true" />
</template>

<script setup lang="ts">
import { usePreferredReducedMotion, useRafFn } from '@vueuse/core'
import { onMounted, useTemplateRef, watchEffect } from 'vue'
import { useThemeStore } from '@/stores/theme'

const theme = useThemeStore()
const canvas = useTemplateRef('canvas')
const motion = usePreferredReducedMotion()
const period = 2800
const cx = 26.75
const cy = 13.15
const radii = [13.11, 15.57, 13.69, 16.72, 26.85, 35.32, 26.75, 16.91]

// Clockwise from north. Each spoke has three line / cubic pairs, the last at its base.
// prettier-ignore
const spokes = [
  [24.2641, 1.28112, 24.2641, 0.597502, 24.8208, 0.0412444, 25.5074, 0.0412444, 27.9959, 0.0412444, 28.6824, 0.0412444, 29.241, 0.595629, 29.241, 1.28112, 29.241, 4.10736, 29.241, 5.21238, 30.5859, 5.76489, 31.3684, 4.98014],
  [35.1002, 1.24179, 35.5854, 0.756701, 36.3717, 0.754828, 36.8607, 1.23617, 38.625, 2.98361, 39.1122, 3.46682, 39.1141, 4.2497, 38.6307, 4.73666, 35.2224, 8.151, 34.4418, 8.93201, 34.9986, 10.2637, 36.1046, 10.2637],
  [39.1235, 10.2637, 39.8514, 10.2637, 40.4401, 10.8518, 40.4401, 11.5747, 40.4401, 13.9814, 40.4401, 14.665, 39.8834, 15.2213, 39.195, 15.2213, 35.2977, 15.2213, 34.1898, 15.2213, 33.633, 16.5567, 34.4174, 17.3358],
  [39.4508, 22.3477, 39.9361, 22.831, 39.9361, 23.6157, 39.4508, 24.1008, 37.6902, 25.852, 37.2049, 26.3352, 36.4168, 26.3352, 35.9297, 25.852, 31.3627, 21.3045, 30.5784, 20.5235, 29.2392, 21.076, 29.2392, 22.1811],
  [29.2392, 38.762, 29.2392, 39.4457, 28.6824, 40.0019, 27.994, 40.0019, 25.5055, 40.0019, 24.819, 40.0019, 24.2603, 39.4475, 24.2603, 38.762, 24.2603, 22.1324, 24.2603, 21.0273, 22.9173, 20.4748, 22.133, 21.2596],
  [4.41644, 39.0111, 3.93116, 39.4962, 3.14493, 39.4981, 2.65588, 39.0168, 0.891564, 37.2693, 0.404401, 36.7861, 0.40252, 36.0032, 0.885921, 35.5163, 19.0388, 17.3339, 19.8194, 16.5529, 19.2627, 15.2213, 18.1567, 15.2213],
  [1.24518, 15.2213, 0.556757, 15.2213, 0, 14.665, 0, 13.9814, 0, 11.5035, 0, 10.8199, 0.556757, 10.2637, 1.24518, 10.2637, 17.2726, 10.2637, 18.3805, 10.2637, 18.9373, 8.92826, 18.1529, 8.14912],
  [13.8531, 3.86762, 13.3678, 3.38441, 13.3678, 2.59966, 13.8531, 2.11457, 15.6137, 0.363387, 16.0989, -0.119827, 16.8871, -0.119827, 17.3742, 0.363387, 22.1405, 5.10937, 22.9249, 5.89038, 24.2641, 5.33787, 24.2641, 4.23284],
]
const hexagon =
  'M24.2773 7.38497C23.7393 7.38497 23.2427 7.66966 22.9738 8.13414L20.4984 12.4025C20.2295 12.867 20.2295 13.4364 20.4984 13.9009L22.9738 18.1693C23.2427 18.6337 23.7393 18.9184 24.2773 18.9184H29.2279C29.7658 18.9184 30.2624 18.6319 30.5314 18.1693L33.0067 13.9009C33.2757 13.4364 33.2757 12.8651 33.0067 12.4025L30.5314 8.13414C30.2624 7.66966 29.7658 7.38497 29.2279 7.38497H24.2773Z'

// Align the next spoke with this one so a 45° turn restores the original silhouette.
const rays = spokes.map((points, index) => {
  const angle = (index * Math.PI) / 4
  const next = spokes[(index + 1) % spokes.length]
  const target: number[] = []
  for (let i = 0; i < next.length; i += 2) {
    const x = next[i] - cx
    const y = next[i + 1] - cy
    target.push(cx + (x + y) * Math.SQRT1_2, cy + (y - x) * Math.SQRT1_2)
  }
  return { points, target, dx: Math.sin(angle), dy: -Math.cos(angle) }
})

function ease(t: number, start: number, end: number): number {
  const v = Math.max(0, Math.min(1, (t - start) / (end - start)))
  return v * v * (3 - 2 * v)
}

function draw(ctx: CanvasRenderingContext2D, center: Path2D, t: number): void {
  const fold = ease(t, 0.06, 0.39) - ease(t, 0.56, 0.88)
  const spring = ease(t, 0.77, 0.87) - ease(t, 0.87, 0.98)
  const turn = ease(t, 0.31, 0.68) - 0.09 * (ease(t, 0.09, 0.28) - ease(t, 0.28, 0.46))
  const blend = ease(t, 0.39, 0.56)
  const shifts = radii.map((radius) => (12.55 - radius) * fold + (radius - 10) * 0.052 * spring)
  const path = new Path2D()
  rays.forEach(({ points, target, dx, dy }, index) => {
    const shift = shifts[index] * (1 - blend) + shifts[(index + 1) % rays.length] * blend
    const p = points.map(
      (value, i) => value + (target[i] - value) * blend + (i < 16 ? shift * (i % 2 ? dy : dx) : 0),
    )
    for (let i = 0; i < p.length; i += 8) {
      if (index === 0 && i === 0) path.moveTo(p[i], p[i + 1])
      else path.lineTo(p[i], p[i + 1])
      path.bezierCurveTo(p[i + 2], p[i + 3], p[i + 4], p[i + 5], p[i + 6], p[i + 7])
    }
  })
  path.closePath()
  // Counter-rotate the opening by one face in addition to the spokes' turn.
  path.addPath(
    center,
    new DOMMatrix()
      .translate(cx, cy)
      .rotate(-105 * turn)
      .translate(-cx, -cy),
  )

  ctx.clearRect(0, 0, ctx.canvas.width, ctx.canvas.height)
  ctx.save()
  const scale = ctx.canvas.width / 50.55
  ctx.scale(scale, scale)
  ctx.translate(5.055 - 6.53 * fold + cx, 5.275 + 6.85 * fold + cy)
  ctx.rotate((turn * Math.PI) / 4)
  ctx.translate(-cx, -cy)
  ctx.fill(path, 'evenodd')
  ctx.restore()
}

onMounted(() => {
  const ctx = canvas.value?.getContext('2d')
  if (!ctx) return
  const center = new Path2D(hexagon)
  let elapsed = 0
  const { pause, resume } = useRafFn(
    ({ delta }) => {
      elapsed = (elapsed + Math.min(delta, 64)) % period
      draw(ctx, center, elapsed / period)
    },
    { immediate: false },
  )

  watchEffect(() => {
    ctx.fillStyle = theme.getCurrentTheme === 'dark' ? '#79adff' : '#2673fd'
    elapsed = 0
    draw(ctx, center, 0)
    if (motion.value === 'reduce') pause()
    else resume()
  })
})
</script>

<style scoped>
canvas {
  display: block;
  width: 100%;
  height: auto;
}
</style>
