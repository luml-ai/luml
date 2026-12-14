<script setup lang="ts">
import { X } from '@lucide/vue'
import { ref, watch } from 'vue'
import {
  DialogClose,
  DialogContent,
  DialogOverlay,
  DialogPortal,
  DialogRoot,
  DialogTitle,
} from 'reka-ui'
import { clearTooltipNavigation } from './tooltip'

defineOptions({ inheritAttrs: false })
const props = withDefaults(
  defineProps<{
    header?: string
    draggable?: boolean
    modal?: boolean
    closable?: boolean
    flush?: boolean
    closeOnEscape?: boolean
    dismissableMask?: boolean
  }>(),
  { modal: true, closable: true, closeOnEscape: true },
)
const visible = defineModel<boolean>('visible', { default: false })
const emit = defineEmits<{ show: []; hide: []; afterHide: [] }>()
const position = ref<{ left: string; top: string }>()
watch(visible, (open) => {
  if (open) position.value = undefined
  else emit('hide')
})

function startDrag(event: PointerEvent): void {
  if (!props.draggable || event.button !== 0 || (event.target as Element).closest('button')) return
  const heading = event.currentTarget as HTMLElement
  const bounds = heading.parentElement!.getBoundingClientRect()
  heading.setPointerCapture(event.pointerId)
  const drag = (move: PointerEvent): void => {
    const x = Math.max(
      0,
      Math.min(window.innerWidth - bounds.width, bounds.left + move.clientX - event.clientX),
    )
    const y = Math.max(
      0,
      Math.min(window.innerHeight - bounds.height, bounds.top + move.clientY - event.clientY),
    )
    position.value = { left: x + bounds.width / 2 + 'px', top: y + bounds.height / 2 + 'px' }
  }
  heading.addEventListener('pointermove', drag)
  heading.addEventListener(
    'lostpointercapture',
    () => heading.removeEventListener('pointermove', drag),
    { once: true },
  )
}
</script>
<template>
  <DialogRoot v-model:open="visible" :modal="modal">
    <DialogPortal>
      <DialogOverlay class="lui-mask" />
      <DialogContent
        class="lui-dialog"
        :style="position"
        :aria-modal="modal"
        :aria-describedby="undefined"
        @open-auto-focus="clearTooltipNavigation"
        v-bind="$attrs"
        @interact-outside="!dismissableMask && $event.preventDefault()"
        @escape-key-down="!closeOnEscape && $event.preventDefault()"
      >
        <div
          class="heading"
          :class="{ draggable }"
          @pointerdown="startDrag"
          @vue:mounted="emit('show')"
          @vue:unmounted="emit('afterHide')"
        >
          <DialogTitle class="title">
            <slot name="header">{{ header }}</slot>
          </DialogTitle>
          <DialogClose v-if="closable" class="lui-action" aria-label="Close">
            <slot name="close-icon"><X :size="18" /></slot>
          </DialogClose>
        </div>
        <div class="body" :class="{ flush }"><slot /></div>
        <div v-if="$slots.footer" class="footer"><slot name="footer" /></div>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>
<style scoped>
:global(.lui-mask) {
  position: fixed;
  inset: 0;
  background: var(--p-mask-background);
  z-index: 1000;
}
:global(.lui-dialog) {
  position: fixed;
  z-index: 1000;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  display: flex;
  flex-direction: column;
  box-sizing: border-box;
  width: fit-content;
  max-width: calc(100vw - 2rem);
  max-height: 90dvh;
  overflow-wrap: anywhere;
  color: var(--p-dialog-color);
  background: var(--p-dialog-background);
  border: 1px solid var(--p-dialog-border-color);
  border-radius: var(--p-dialog-border-radius);
  box-shadow: var(--p-dialog-shadow);
}
.heading,
.footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--p-dialog-header-padding);
  gap: var(--p-dialog-header-gap);
}
.draggable {
  cursor: move;
  touch-action: none;
  user-select: none;
}
.title {
  margin: 0;
  font-size: var(--p-dialog-title-font-size);
  font-weight: var(--p-dialog-title-font-weight);
}
.lui-action {
  flex: none;
  width: var(--p-button-icon-only-width);
  height: var(--p-button-icon-only-width);
  border-radius: 50%;
  color: var(--p-text-muted-color);
}
.lui-action:hover {
  background: var(--p-content-hover-background);
}
.body {
  flex: 1 1 auto;
  overflow: auto;
}
.body:not(.flush) {
  padding: 0 var(--p-dialog-header-padding) var(--p-dialog-header-padding);
}
.footer {
  justify-content: flex-end;
  gap: var(--p-dialog-footer-gap);
  padding-top: 0;
}
</style>
