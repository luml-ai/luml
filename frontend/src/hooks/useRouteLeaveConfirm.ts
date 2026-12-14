import { type ConfirmationOptions, useConfirm } from '@luml/lui'
import { onBeforeMount, onBeforeUnmount, ref } from 'vue'
import { type NavigationGuardNext, useRouter } from 'vue-router'

export const useRouteLeaveConfirm = (confirmationOptions: ConfirmationOptions) => {
  const router = useRouter()
  const confirm = useConfirm()
  const guard = ref(true)

  function setGuard(value: boolean) {
    guard.value = value
  }

  function accept(next: NavigationGuardNext) {
    next()
  }

  const confirmExit = (next: NavigationGuardNext) => {
    confirm.require({ ...confirmationOptions, accept: () => accept(next) })
  }

  const removeGuard = router.beforeEach((to, from, next) => {
    if (!guard.value) return next()

    confirmExit(next)
  })

  function onBeforeUnload(event: BeforeUnloadEvent) {
    if (!guard.value) return
    event.preventDefault()
  }

  onBeforeMount(() => {
    window.addEventListener('beforeunload', onBeforeUnload)
  })

  onBeforeUnmount(() => {
    removeGuard()
    window.removeEventListener('beforeunload', onBeforeUnload)
  })

  return { setGuard }
}
