import { AxiosError } from 'axios'

/** Error codes the backend answers when the stored LUML API key is missing or rejected. */
export const LUML_API_KEY_MISSING = 'luml-api-key-missing'
export const LUML_API_KEY_INVALID = 'luml-api-key-invalid'

const codedDetail = (error: unknown): { code?: unknown; message?: unknown } | null => {
  if (!(error instanceof AxiosError)) return null
  const detail = error.response?.data?.detail
  return detail && typeof detail === 'object' ? detail : null
}

export const getErrorCode = (error: unknown): string | null => {
  const code = codedDetail(error)?.code
  return typeof code === 'string' ? code : null
}

export const getErrorMessage = (error: unknown, defaultMessage = 'Unknown error') => {
  if (typeof error === 'string') return error
  if (error instanceof AxiosError) {
    const message = codedDetail(error)?.message
    if (typeof message === 'string') return message
    return error.response?.data?.detail || error.message
  }
  if (error instanceof Error) return error.message
  return defaultMessage
}
