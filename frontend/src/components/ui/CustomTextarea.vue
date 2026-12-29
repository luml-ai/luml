<template>
  <div ref="wrapperRef">
    <LuiTextarea
      v-bind="attrs"
      class="textarea"
      :class="{ scrollable: isScrollable }"
      :style="{ maxHeight: props.maxHeight + 'px' }"
    ></LuiTextarea>
  </div>
</template>

<script setup lang="ts">
import { LuiTextarea } from '@luml/lui'
import { onMounted, onUnmounted, ref, useAttrs } from 'vue'

type Props = {
  maxHeight: number
}

const props = defineProps<Props>()

defineOptions({ inheritAttrs: false })
const attrs = useAttrs()

const wrapperRef = ref()
const isScrollable = ref(false)
let observer: ResizeObserver | null = null

onMounted(() => {
  observer = new ResizeObserver((entries) => {
    for (const entry of entries) {
      isScrollable.value = entry.contentRect.height > props.maxHeight
    }
  })

  if (wrapperRef.value) {
    observer.observe(wrapperRef.value)
  }
})

onUnmounted(() => {
  if (observer) {
    observer.disconnect()
  }
})
</script>

<style scoped>
.textarea {
  resize: none;
}
.textarea.scrollable {
  overflow-y: auto !important;
}
</style>
