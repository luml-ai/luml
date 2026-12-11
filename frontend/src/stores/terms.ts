import { defineStore } from 'pinia'
import { ref } from 'vue'
import { api } from '@/lib/api'
import type { ITerms } from '@/lib/api/api.interfaces'

export const useTermsStore = defineStore('terms', () => {
  const terms = ref<ITerms | null>(null)
  let request: Promise<void> | undefined

  const loadTerms = () => {
    request ??= api.getTerms().then(
      (data) => {
        terms.value = data
      },
      () => {
        request = undefined
      },
    )
    return request
  }

  const reloadTerms = () => {
    request = undefined
    return loadTerms()
  }

  return { terms, loadTerms, reloadTerms }
})
