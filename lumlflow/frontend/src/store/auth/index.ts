import { ref } from 'vue'
import { defineStore } from 'pinia'
import { apiService } from '@/api/api.service'
import { getErrorCode, LUML_API_KEY_INVALID, LUML_API_KEY_MISSING } from '@/helpers/errors'

/** Why the API key dialog was opened by an upload: no key yet, or LUML rejected the saved one. */
export type ApiKeyReason = 'missing' | 'invalid'

/** Thrown by `withApiKey` when the user closes the API key dialog without saving a key. */
export class ApiKeyDismissedError extends Error {
  constructor() {
    super('LUML API key dialog was closed')
    this.name = 'ApiKeyDismissedError'
  }
}

export const isApiKeyDismissed = (error: unknown) => error instanceof ApiKeyDismissedError

/** The reason to ask for a LUML API key, given a backend error code; null for any other error. */
export function apiKeyReasonOf(code: string | null | undefined): ApiKeyReason | null {
  if (code === LUML_API_KEY_MISSING) return 'missing'
  if (code === LUML_API_KEY_INVALID) return 'invalid'
  return null
}

export const useAuthStore = defineStore('auth', () => {
  const isAuthenticated = ref<boolean>(false)
  const apiKeyModalVisible = ref<boolean>(false)
  const apiKeyReason = ref<ApiKeyReason | null>(null)
  let waiters: Array<(saved: boolean) => void> = []

  function settle(saved: boolean) {
    const pending = waiters
    waiters = []
    for (const resolve of pending) resolve(saved)
  }

  async function checkAuth() {
    const { has_key } = await apiService.checkAuth()
    isAuthenticated.value = has_key
    return isAuthenticated.value
  }

  /** Opens the API key dialog; resolves true once a key is saved, false when it is closed. */
  function requestApiKey(reason: ApiKeyReason): Promise<boolean> {
    apiKeyReason.value = reason
    apiKeyModalVisible.value = true
    return new Promise((resolve) => waiters.push(resolve))
  }

  /** True when a key is stored or the user saves one now, false when they close the dialog. */
  async function ensureAuth() {
    if (await checkAuth()) return true
    return requestApiKey('missing')
  }

  /**
   * Runs `run`, and when it fails on the LUML API key asks for a new one and runs it again once
   * saved. Rejects with `ApiKeyDismissedError` when the dialog is closed; other errors pass through.
   */
  async function withApiKey<T>(run: () => Promise<T>): Promise<T> {
    for (;;) {
      try {
        return await run()
      } catch (error) {
        const reason = apiKeyReasonOf(getErrorCode(error))
        if (!reason) throw error
        if (!(await requestApiKey(reason))) throw new ApiKeyDismissedError()
      }
    }
  }

  async function setApiKey(apiKey: string) {
    await apiService.setApiKey(apiKey)
    isAuthenticated.value = true
    settle(true)
  }

  function showApiKeyModal() {
    apiKeyModalVisible.value = true
  }

  function hideApiKeyModal() {
    apiKeyModalVisible.value = false
    apiKeyReason.value = null
    settle(false)
  }

  return {
    isAuthenticated,
    checkAuth,
    ensureAuth,
    requestApiKey,
    withApiKey,
    setApiKey,
    showApiKeyModal,
    apiKeyModalVisible,
    apiKeyReason,
    hideApiKeyModal,
  }
})
