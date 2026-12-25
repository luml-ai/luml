import { ref, watch } from 'vue'
import { captureFrame } from '@/helpers/videoFrame'
import { usePanelProvider } from '@/hooks/usePanelProvider'

const MAX_CAPTURES = 4
let running = 0
const waiting: (() => void)[] = []

async function limited(task: () => Promise<void>) {
  if (running < MAX_CAPTURES) running++
  else await new Promise<void>((resolve) => waiting.push(resolve))
  try {
    await task()
  } finally {
    const next = waiting.shift()
    if (next) next()
    else running--
  }
}

/** Keeps one small frame per recording. The recording itself is released after the capture. */
export function useVideoThumbnail(
  modelId: () => string,
  path: () => string | undefined,
  visible: () => boolean,
) {
  const provider = usePanelProvider()
  const frame = ref<string>()
  const failed = ref(false)

  watch(
    [modelId, path, visible],
    async ([id, name, shown], [oldId, oldName], onCleanup) => {
      if (id !== oldId || name !== oldName) {
        frame.value = undefined
        failed.value = false
      }
      if (!name || !shown || frame.value) return
      failed.value = false
      const controller = new AbortController()
      const { signal } = controller
      onCleanup(() => controller.abort())
      await limited(async () => {
        if (signal.aborted) return
        try {
          const data = await provider().readAttachment?.(id, name)
          if (signal.aborted) return
          if (!data?.size) throw new Error('Empty attachment')
          const image = await captureFrame(data, signal)
          if (!signal.aborted) frame.value = image
        } catch {
          if (!signal.aborted) failed.value = true
        }
      })
    },
    { immediate: true },
  )
  return { frame, failed }
}
