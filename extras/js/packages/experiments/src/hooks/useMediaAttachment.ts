import { computed, nextTick, ref, shallowRef, watch } from 'vue'
import { useObjectUrl } from '@vueuse/core'
import { usePanelProvider } from '@/hooks/usePanelProvider'
import { downloadFileFromBlob } from '@/helpers/files'

export function useMediaAttachment(
  modelId: () => string,
  path: () => string | undefined,
  fileStem: () => string,
  /**
   * Keep the previous file of the same run until the next one is read, so that a picture does
   * not blink. `stale` is true meanwhile: the caller must mark the picture as not the selected one.
   */
  keepWhileLoading: () => boolean = () => false,
) {
  const provider = usePanelProvider()
  const failed = ref(false)
  const blob = shallowRef<Blob>()
  const stale = ref(false)
  const url = useObjectUrl(blob)
  const fileName = computed(() => {
    const extension = path()?.match(/\.(png|jpe?g|gif|webp|wav|mp3|ogg|mp4|webm|ogv)$/i)?.[0] ?? ''
    return fileStem().replace(/[/\\]/g, '_') + extension
  })

  watch(
    [modelId, path],
    async ([id, name], previous, onCleanup) => {
      // Another run's picture is never kept: it would show under the new run's name.
      stale.value = !!blob.value && !!name && previous?.[0] === id && keepWhileLoading()
      if (!stale.value) blob.value = undefined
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
        if (active) {
          blob.value = undefined
          failed.value = true
        }
      }
      if (active) stale.value = false
    },
    { immediate: true },
  )

  function download() {
    if (blob.value && !stale.value) downloadFileFromBlob(blob.value, fileName.value)
  }
  return { url, failed, stale, fileName, download }
}
