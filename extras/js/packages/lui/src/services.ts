import { inject, shallowReactive, type InjectionKey, type Plugin } from 'vue'
import type { Severity } from './types'

export interface ToastMessageOptions {
  severity?: 'info' | 'success' | 'warn' | 'error' | 'secondary' | 'contrast'
  summary?: string
  detail?: string
  action?: { label: string; onClick: () => void }
  life?: number
  closable?: boolean
}

interface ConfirmButton {
  label?: string
  severity?: Severity
  outlined?: boolean
  variant?: 'outlined' | 'text' | 'link'
}

export interface ConfirmationOptions {
  group?: string
  message: string
  header?: string
  accept?: () => void
  reject?: () => void
  onHide?: () => void
  acceptLabel?: string
  rejectLabel?: string
  acceptProps?: ConfirmButton
  rejectProps?: ConfirmButton
}

interface Services {
  messages: Map<number, ToastMessageOptions>
  confirmations: Map<string | undefined, ConfirmationOptions>
  nextId: number
}

const servicesKey: InjectionKey<Services> = Symbol('LuiServices')

export const LuiServices: Plugin = {
  install(app): void {
    app.provide(servicesKey, {
      messages: shallowReactive(new Map()),
      confirmations: shallowReactive(new Map()),
      nextId: 0,
    })
  },
}

export function useServices(): Services {
  const services = inject(servicesKey)
  if (!services) throw new Error('Install LuiServices with app.use(LuiServices) before mounting.')
  return services
}

export function useToast(): { add(message: ToastMessageOptions): void; removeAllGroups(): void } {
  const services = useServices()
  return {
    add(message: ToastMessageOptions): void {
      services.messages.set(++services.nextId, message)
    },
    removeAllGroups(): void {
      services.messages.clear()
    },
  }
}

export function useConfirm(): { require(options: ConfirmationOptions): void; close(): void } {
  const { confirmations } = useServices()
  return {
    require(options: ConfirmationOptions): void {
      confirmations.set(options.group, options)
    },
    close(): void {
      confirmations.clear()
    },
  }
}
