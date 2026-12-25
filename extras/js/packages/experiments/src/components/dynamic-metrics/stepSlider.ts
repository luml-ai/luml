import type { ComponentOptions } from 'vue'
import { Slider } from 'primevue'

type SliderInstance = {
  min: number
  max: number
  initX: number
  barWidth: number
  updateModel: (event: Event, value: number) => void
}

const base = Slider as unknown as ComponentOptions

/**
 * PrimeVue rounds a dragged value towards the previous one, so with a few steps the thumb stays
 * in place until the pointer reaches the very end of the track. This slider takes the nearest step.
 */
export default {
  ...base,
  methods: {
    ...base.methods,
    setValue(this: SliderInstance, event: MouseEvent | TouchEvent) {
      const { pageX } = 'touches' in event ? event.touches[0]! : event
      const position = (pageX - this.initX) / this.barWidth
      this.updateModel(event, Math.round(this.min + position * (this.max - this.min)))
    },
  },
} as unknown as typeof Slider
