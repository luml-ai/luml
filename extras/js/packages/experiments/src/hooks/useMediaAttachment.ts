import { computed, nextTick, ref, shallowRef, watch } from 'vue'
import { useObjectUrl } from '@vueuse/core'
import { usePanelProvider } from '@/hooks/usePanelProvider'
import { downloadFileFromBlob } from '@/helpers/files'

export function useMediaAttachment(
  modelId: () => string,
  path: () => string | undefined,
  fileStem: () => string,
) {
  const provider = usePanelProvider()
  const failed = ref(false)
  const blob = shallowRef<Blob>()
  const url = useObjectUrl(blob)
  const fileName = computed(() => {
    const extension = path()?.match(/\.(png|jpe?g|gif|webp|wav|mp3|ogg|mp4|webm|ogv)$/i)?.[0] ?? ''
    return fileStem().replace(/[/\\]/g, '_') + extension
  })

  watch(
    [modelId, path],
    async ([id, name], _, onCleanup) => {
      blob.value = undefined
      failed.value = false
      if (!name) return
      let active = true
      onCleanup(() => {
        active = false
      })
      // The table can replace its initial cells while registering columns.
      await nextTick()
      if (!active) return
      try {
        const data = await provider().readAttachment?.(id, name)
        if (!data?.size) throw new Error('Empty attachment')
        if (active) blob.value = data
      } catch {
        if (active) failed.value = true
      }
    },
    { immediate: true },
  )

  function download() {
    if (blob.value) downloadFileFromBlob(blob.value, fileName.value)
  }
  return { url, failed, fileName, download }
}
