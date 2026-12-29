import type { MetricBucketsResponse, Rerun } from './types'

export function shiftedTime(run: Rerun, step: number, logged: number) {
  let time = logged
  for (const [end, gap] of run.previous_shifts ?? []) {
    if (step > end) time -= gap
  }
  if (step > run.step) time -= run.time_shift_ms ?? 0
  return time
}

/** A bucket can span the checkpoint, so shift its two endpoints independently. */
export function alignRerunTimes(data: MetricBucketsResponse, run?: Rerun) {
  if (run?.time_shift_ms == null || run.origin_ms == null) return data
  for (const series of data.series) {
    if (series.key.startsWith('system/')) continue
    for (const bucket of series.buckets) {
      if (bucket.start_ms === undefined) continue
      bucket.start_ms = run.origin_ms
      if (bucket.first_logged_ms != null)
        bucket.first_logged_ms = shiftedTime(run, bucket.first_step, bucket.first_logged_ms)
      if (bucket.last_logged_ms != null)
        bucket.last_logged_ms = shiftedTime(run, bucket.last_step, bucket.last_logged_ms)
    }
  }
  return data
}
