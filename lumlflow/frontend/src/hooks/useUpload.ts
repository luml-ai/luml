import type { UploadArtifactPayload } from '@/components/upload/upload.interface'
import { apiService } from '@/api/api.service'
import { api } from '@/api/client'
import { errorToast } from '@/toasts'
import { getErrorCode, getErrorMessage } from '@/helpers/errors'
import { apiKeyReasonOf } from '@/store/auth'
import { useToast } from '@luml/lui'
import { getCurrentScope, onScopeDispose, ref } from 'vue'

export interface UploadedArtifact {
  name?: string
  type?: string
}

/** One plain line naming what an upload created, e.g. "1 model and 1 experiment". */
export function describeUploaded(artifacts: UploadedArtifact[]): string {
  const counts = new Map<string, number>()
  for (const artifact of artifacts) {
    const type = artifact.type || 'artifact'
    counts.set(type, (counts.get(type) ?? 0) + 1)
  }
  const parts = [...counts].map(([type, count]) => `${count} ${type}${count === 1 ? '' : 's'}`)
  if (parts.length === 0) return 'Uploaded to LUML'
  const listed =
    parts.length === 1 ? parts[0] : `${parts.slice(0, -1).join(', ')} and ${parts.at(-1)}`
  return `Uploaded ${listed} to LUML`
}

export const useUpload = () => {
  const toast = useToast()
  const controller = new AbortController()
  const readers = new Set<ReadableStreamDefaultReader<Uint8Array>>()
  const resetTimers = new Set<ReturnType<typeof setTimeout>>()
  let disposed = false

  if (getCurrentScope()) {
    onScopeDispose(() => {
      disposed = true
      controller.abort()
      for (const reader of readers) void reader.cancel().catch(() => {})
      for (const timer of resetTimers) clearTimeout(timer)
      loading.value = false
    })
  }

  const progress = ref<number | null>(null)
  const error = ref<string | null>(null)
  /** The backend's code for `error`, when it sent one (e.g. a rejected LUML API key). */
  const errorCode = ref<string | null>(null)
  const complete = ref<boolean>(false)
  /** What the finished upload created in LUML, as the backend reported it. */
  const uploaded = ref<UploadedArtifact[]>([])
  const loading = ref<boolean>(false)

  async function upload(payload: UploadArtifactPayload) {
    await follow(() => apiService.uploadArtifact(payload))
  }

  async function follow(start: () => Promise<{ job_id: string }>) {
    if (disposed) return
    try {
      loading.value = true
      error.value = null
      errorCode.value = null
      const response = await start()
      if (!disposed) await initProgressWatch(response.job_id)
    } catch (err) {
      loading.value = false
      if (disposed) return
      const code = getErrorCode(err)
      // A LUML API key problem is left to the caller, which asks for a new key.
      if (apiKeyReasonOf(code)) {
        errorCode.value = code
        error.value = getErrorMessage(err)
      } else toast.add(errorToast(err))
    }
  }

  function reset() {
    progress.value = null
    error.value = null
    errorCode.value = null
    complete.value = false
    uploaded.value = []
  }

  async function initProgressWatch(jobId: string) {
    reset()
    const { data: stream } = await api.get<ReadableStream<Uint8Array>>(
      `/luml/artifact/${jobId}/progress`,
      { adapter: 'fetch', responseType: 'stream', signal: controller.signal },
    )
    const reader = stream.getReader()
    if (disposed) {
      await reader.cancel()
      return
    }
    readers.add(reader)
    const decoder = new TextDecoder()
    let buffer = ''
    function handleEvent(event: string) {
      const data = JSON.parse(event.slice('data: '.length))
      if (data.type === 'progress') {
        progress.value = data.percent
      } else if (data.type === 'complete') {
        if (progress.value) {
          progress.value = 100
        }
        uploaded.value = Array.isArray(data.artifacts) ? data.artifacts : []
        complete.value = true
        loading.value = false
        const timer = setTimeout(() => {
          resetTimers.delete(timer)
          reset()
        }, 3000)
        resetTimers.add(timer)
      } else if (data.type === 'error') {
        errorCode.value = data.code ?? null
        error.value = data.message
        loading.value = false
      } else if (data.type === 'not_found') {
        error.value = 'Upload not found. Please try again.'
        loading.value = false
      }
    }
    try {
      while (!disposed && !complete.value && !error.value) {
        const { value, done } = await reader.read()
        if (done || disposed) break
        buffer += decoder.decode(value, { stream: true })
        let boundary: number
        while ((boundary = buffer.indexOf('\n\n')) !== -1) {
          const event = buffer.slice(0, boundary)
          buffer = buffer.slice(boundary + 2)
          if (event.startsWith('data: ')) handleEvent(event)
        }
      }
    } finally {
      readers.delete(reader)
      await reader.cancel()
      if (!disposed && !complete.value) {
        error.value = error.value ?? 'Failed to receive upload progress. Please try again.'
        loading.value = false
      }
    }
  }

  return { progress, error, errorCode, upload, follow, complete, uploaded, loading }
}
