import { ARTIFACTS_COLORS } from '@/constants/colors'
import type { Validator } from '@/lib/api/satellites/interfaces'
import {
  Tasks,
  type ClassificationMetrics,
  type RegressionMetrics,
  type TrainingData,
} from '@/lib/data-processing/interfaces'
import { FNNX_PRODUCER_TAGS_MANIFEST_ENUM, FnnxService } from '@/lib/fnnx/FnnxService'
import type { ProviderSetting } from '@/lib/promt-fusion/prompt-fusion.interfaces'
import { z } from 'zod'
import { dump } from 'js-yaml'

export const getMetrics = (
  data: Pick<
    TrainingData<ClassificationMetrics | RegressionMetrics>,
    'test_metrics' | 'train_metrics'
  >,
  task: Tasks,
  metricsType: 'test_metrics' | 'train_metrics',
) => {
  if (task === Tasks.TABULAR_CLASSIFICATION) {
    const metrics = data?.[metricsType] as ClassificationMetrics
    return FnnxService.getClassificationMetricsV1(metrics)
  } else {
    const metrics = data?.[metricsType] as RegressionMetrics
    return FnnxService.getRegressionMetricsV1(metrics)
  }
}

export const getFormattedMetric = (num: number | null | undefined) => {
  if (num === null || num === undefined || Number.isNaN(num)) return '—'
  if (num === 0) return '0'
  const orderOfMagnitude = Math.log10(Math.abs(num))
  if (orderOfMagnitude > 5 || orderOfMagnitude < -2) return formatNumberScientific(num)
  else if (orderOfMagnitude > 2) return num.toFixed()
  return num.toFixed(2)
}

export const getMetricsCards = (
  testValues: string[],
  trainingValues: string[],
  tag: FNNX_PRODUCER_TAGS_MANIFEST_ENUM,
) => {
  let titles: string[] = []
  if (tag === FNNX_PRODUCER_TAGS_MANIFEST_ENUM.tabular_classification_v1) {
    titles = ['Balanced accuracy', 'Precision', 'Recall', 'F1 score']
  } else if (tag === FNNX_PRODUCER_TAGS_MANIFEST_ENUM.forecasting_v1) {
    titles = ['Mean Absolute Error', 'Root Mean Squared Error', 'Mean Absolute % Error', 'R² Score']
  } else {
    titles = ['Mean Squared Error', 'Root Mean Squared Error', 'Mean Absolute Error', 'R² Score']
  }
  return titles.map((title, index) => ({
    title,
    items: [{ value: testValues[index] }, { value: trainingValues[index] }],
  }))
}

export const toPercent = (float: number) => Number((float * 100).toFixed())

export const fixNumber = (float: number | null | undefined, decimals: number) => {
  if (float === null || float === undefined || Number.isNaN(float)) return '—'
  return float === 0 ? '0' : float.toFixed(decimals)
}

export const convertObjectToCsvBlob = (data: object) => {
  const headers = Object.keys(data)
  const rows = []
  const maxLength = Math.max(...headers.map((key) => (data[key as keyof typeof data] as []).length))
  for (let i = 0; i < maxLength; i++) {
    const row = headers.map((header) => data[header as keyof typeof data][i] ?? '')
    rows.push(row)
  }
  return new Blob([rowsToCsv([headers, ...rows])], { type: 'text/csv;charset=utf-8;' })
}

export const rowsToCsv = (rows: unknown[][]) => {
  return rows
    .map((row) =>
      row
        .map((item) => {
          const value = typeof item === 'object' ? JSON.stringify(item) : String(item)
          return /[",\r\n]/.test(value) ? `"${value.replace(/"/g, '""')}"` : value
        })
        .join(','),
    )
    .join('\n')
}

export const formatNumberScientific = (num: number, significantDigits = 3) => {
  return new Intl.NumberFormat('en', {
    notation: 'scientific',
    maximumSignificantDigits: significantDigits,
  }).format(num)
}

export const cutStringOnMiddle = (string: string, length = 20) => {
  if (string.length < length) return string
  const startSubstring = string.slice(0, Math.floor(length / 2))
  const endSubstring = string.slice(Math.floor(-length / 2))
  return `${startSubstring}...${endSubstring}`
}

export const parseProviderSettingsToObject = (settings: ProviderSetting[] | null) => {
  if (!settings) return {}
  return (
    settings.reduce((acc: Record<string, string>, setting) => {
      acc[setting.id] = setting.value
      return acc
    }, {}) || {}
  )
}

export const getSha256 = async (buffer: ArrayBuffer): Promise<string> => {
  const hashBuffer = await crypto.subtle.digest('SHA-256', buffer)
  return [...new Uint8Array(hashBuffer)].map((b) => b.toString(16).padStart(2, '0')).join('')
}

const SIZE_UNITS = ['B', 'KB', 'MB', 'GB', 'TB']

export const getSizeText = (size: number) => {
  let value = size
  let unitIndex = 0
  while (unitIndex < SIZE_UNITS.length - 1 && Number(value.toFixed(2)) >= 1000) {
    value /= 1000
    unitIndex++
  }
  return value.toFixed(2) + ' ' + SIZE_UNITS[unitIndex]
}

export const downloadFileFromBlob = (blob: Blob, fileName: string) => {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(blob)
  link.download = fileName
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
  URL.revokeObjectURL(link.href)
}

export const getLastUpdateText = (date: string | number | Date) => {
  const now = new Date()
  const updated = new Date(date)
  const diffMs = now.getTime() - updated.getTime()

  const diffSec = Math.floor(diffMs / 1000)
  const diffMin = Math.floor(diffSec / 60)
  const diffHr = Math.floor(diffMin / 60)
  const diffDay = Math.floor(diffHr / 24)
  const diffWeek = Math.floor(diffDay / 7)
  const diffMonth = Math.floor(diffDay / 30)
  const diffYear = Math.floor(diffDay / 365)

  if (diffHr < 1) {
    const mins = Math.max(1, diffMin)
    return `Last updated ${mins} minute${mins === 1 ? '' : 's'} ago`
  }

  if (diffDay < 1) {
    return `Last updated ${diffHr} hour${diffHr === 1 ? '' : 's'} ago`
  }

  if (diffDay < 7) {
    return `Last updated ${diffDay} day${diffDay === 1 ? '' : 's'} ago`
  }

  if (diffDay < 30) {
    return `Last updated ${diffWeek} week${diffWeek === 1 ? '' : 's'} ago`
  }

  if (diffDay < 365) {
    return `Last updated ${diffMonth} month${diffMonth === 1 ? '' : 's'} ago`
  }

  return `Last updated ${diffYear} year${diffYear === 1 ? '' : 's'} ago`
}

export interface ApiError {
  message?: string
  code?: string
  name?: string
  details?: string
  response?: {
    status?: number
    headers?: Record<string, unknown>
    detail?: { message?: string }
    data?: {
      detail?: unknown
      conflicting_files?: string[]
    }
  }
}

const REQUEST_PARTS = ['body', 'query', 'path', 'header', 'cookie']

const VALIDATION_SUBJECT =
  /^(String|Input|Value|List|Dictionary|Tuple|Set|Number|Decimal|Date|Datetime|Time|UUID|URL)(?= should )/

const getValidationErrorText = (item: unknown) => {
  if (typeof item === 'string') return item
  const { loc, msg } = (item ?? {}) as { loc?: unknown; msg?: unknown }
  if (typeof msg !== 'string' || !msg) return undefined
  const path = Array.isArray(loc) ? loc : []
  const field = (REQUEST_PARTS.includes(String(path[0])) ? path.slice(1) : path).join('.')
  const text = msg.replace(/^Value error, /, '')
  if (!field) return text
  if (text === 'Field required') return `${field} is required`
  if (VALIDATION_SUBJECT.test(text)) return text.replace(VALIDATION_SUBJECT, field)
  return text.startsWith(`${field} `) ? text : `${field}: ${text}`
}

export const getErrorDetail = (detail: unknown): string | undefined => {
  if (typeof detail === 'string') return detail || undefined
  if (Array.isArray(detail)) {
    const messages = detail.map(getValidationErrorText).filter((text) => !!text)
    return messages.length ? messages.join('; ') : undefined
  }
  const message = (detail as { message?: unknown } | null)?.message
  return typeof message === 'string' && message ? message : undefined
}

const getRateLimitResponse = (error: unknown) => {
  const response = (error as ApiError | null | undefined)?.response
  return response?.status === 429 ? response : undefined
}

export const getRetryAfterSeconds = (error: unknown) => {
  const value = String(getRateLimitResponse(error)?.headers?.['retry-after'] ?? '').trim()
  return /^\d+$/.test(value) ? Number(value) : undefined
}

const getRetryTime = (seconds: number | undefined) => {
  if (seconds === undefined) return 'later'
  if (seconds < 60) return `in ${seconds} second${seconds === 1 ? '' : 's'}`
  const minutes = Math.ceil(seconds / 60)
  return `in ${minutes} minute${minutes === 1 ? '' : 's'}`
}

export const getRateLimitMessage = (error: unknown) => {
  if (!getRateLimitResponse(error)) return undefined
  return `Too many requests. Try again ${getRetryTime(getRetryAfterSeconds(error))}.`
}

export const getErrorMessage = (error: unknown, message = 'Something went wrong') => {
  const err = error as ApiError
  return (
    getRateLimitMessage(error) ||
    getErrorDetail(err?.response?.detail) ||
    getErrorDetail(err?.response?.data?.detail) ||
    err?.message ||
    message
  )
}

export const getNumberOrString = (string: string | number) => {
  const isNumber = !isNaN(+string)
  return isNumber ? +string : string
}

export function isYamlLike(text: string) {
  const trimmed = text.trim()
  if (!trimmed) return false
  if (tryParseJson(text) !== null) return true
  const hasKeyColon = /^[ \t-]*[A-Za-z_][A-Za-z0-9_-]*:\s+\S+/m.test(trimmed)
  const hasMultilineHyphen = /^\s*-\s+/m.test(trimmed)
  const hasYamlStart = /^---\s*$/m.test(trimmed)
  return hasKeyColon || hasMultilineHyphen || hasYamlStart
}

export function jsonToYaml(obj: unknown, indent = 2, lineWidth = 160): string {
  return dump(obj, { indent, lineWidth })
}

export function tryParseJson(text: string) {
  try {
    const trimmed = text.trim()
    if (!trimmed) return null
    return JSON.parse(trimmed)
  } catch {
    return null
  }
}

export function getSatelliteValidator(config: Validator) {
  const message = config.message ? { message: config.message } : undefined

  switch (config.type) {
    case 'min':
      return z.number().min(config.value as number, message)

    case 'max':
      return z.number().max(config.value as number, message)

    case 'regex':
      return z.string().regex(new RegExp(String(config.value)), message)

    case 'equal':
      return z.any().refine((val) => val === config.value, message)

    case 'notEqual':
      return z.any().refine((val) => val !== config.value, message)

    case 'in':
      return z.any().refine((val) => (config.value as unknown[]).includes(val), message)
  }
}

export function combineValidators(validators: z.ZodTypeAny[], required: boolean) {
  let schema: z.ZodTypeAny = required
    ? z.any().refine((value) => value !== null && value !== undefined && value !== '')
    : z.any()

  for (const v of validators) {
    schema = schema.pipe(v)
  }

  return required
    ? schema
    : z.preprocess(
        (value) => (value === null || value === '' ? undefined : value),
        schema.optional(),
      )
}

export const getArtifactColorByIndex = (index: number) => {
  const color = ARTIFACTS_COLORS[index]
  if (color) {
    return color
  } else {
    return getRandomHexColor()
  }
}

const getRandomHexColor = () => {
  return (
    '#' +
    Math.floor(Math.random() * 16777215)
      .toString(16)
      .padStart(6, '0')
  )
}
