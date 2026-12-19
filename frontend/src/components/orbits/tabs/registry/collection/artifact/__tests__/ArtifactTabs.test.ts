import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import ArtifactTabs from '../ArtifactTabs.vue'

function mountTabs(showModelAttachments: boolean, modelAttachmentsDisabled = false) {
  return mount(ArtifactTabs, {
    props: {
      showDataTab: false,
      showCard: true,
      showExperimentSnapshot: true,
      showModelAttachments,
      cardDisabled: false,
      experimentSnapshotDisabled: false,
      modelAttachmentsDisabled,
    },
    global: {
      mocks: {
        $route: { name: 'artifact' },
        $router: { push: vi.fn() },
      },
    },
  })
}

function attachmentsTab(wrapper: ReturnType<typeof mountTabs>) {
  return wrapper.findAll('[role=tab]').find((tab) => tab.text() === 'Attachments')
}

describe('ArtifactTabs', () => {
  it('hides the attachments tab for artifacts that cannot carry attachments', () => {
    expect(attachmentsTab(mountTabs(false))).toBeUndefined()
  })

  it('renders a disabled attachments tab while attachments are not confirmed', () => {
    expect(attachmentsTab(mountTabs(true, true))?.element.hasAttribute('disabled')).toBe(true)
  })

  it('enables the attachments tab once attachments are confirmed', () => {
    expect(attachmentsTab(mountTabs(true, false))?.element.hasAttribute('disabled')).toBe(false)
  })
})
