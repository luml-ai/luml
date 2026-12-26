import { defineStore } from 'pinia'
import { ref } from 'vue'
import { api } from '@/lib/api'
import type { ITerms } from '@/lib/api/api.interfaces'

export type TTermsLoadStatus = 'idle' | 'loading' | 'loaded' | 'failed'

export const useTermsStore = defineStore('terms', () => {
  const terms = ref<ITerms | null>(null)
  const status = ref<TTermsLoadStatus>('idle')
  let request: Promise<void> | undefined

  const loadTerms = () => {
    if (!request) {
      status.value = 'loading'
      const started: Promise<void> = api.getTerms().then(
        (data) => {
          if (request !== started) return
          terms.value = data
          status.value = 'loaded'
        },
        () => {
          if (request !== started) return
          request = undefined
          status.value = 'failed'
        },
      )
      request = started
    }
    return request
  }

  const reloadTerms = () => {
    request = undefined
    return loadTerms()
  }

  return { terms, status, loadTerms, reloadTerms }
})
