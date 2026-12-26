import type { DialogPassThroughOptions } from 'primevue'

export const DIALOG_PT: DialogPassThroughOptions = {
  root: {
    class: 'w-[calc(100vw-32px)] rounded-lg!',
  },
  content: {
    class: 'flex flex-col gap-4',
  },
  header: {
    class: 'text-xl uppercase',
  },
}
