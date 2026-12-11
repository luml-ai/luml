import PrimeVue from 'primevue/config'
import ToastService from 'primevue/toastservice'
import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import ModelAttachments from '../ModelAttachments.vue'
import type { FileNode, ModelAttachmentsProvider } from '../interfaces/interfaces'

const tree: FileNode[] = [
  { name: 'SKILL.md', path: 'SKILL.md', type: 'file', size: 4 },
  {
    name: 'scripts',
    type: 'folder',
    children: [{ name: 'check.py', path: 'scripts/check.py', type: 'file', size: 3 }],
  },
]

const provider: ModelAttachmentsProvider = {
  getTree: () => tree,
  isEmpty: () => false,
  getAttachmentContent: async () => ({ blob: new Blob(['text']), size: 4 }),
}

function mountWith(initialPath?: string) {
  return mount(ModelAttachments, {
    props: { provider, initialPath },
    global: { plugins: [PrimeVue, ToastService], directives: { tooltip: {} } },
  })
}

describe('ModelAttachments initial file', () => {
  it('opens the file at initialPath, also inside a folder', () => {
    const wrapper = mountWith('scripts/check.py')
    expect(wrapper.find('.file-preview').text()).toContain('scripts/check.py')
    wrapper.unmount()
  })

  it('opens no file without initialPath or when the path is not in the tree', () => {
    for (const path of [undefined, 'missing.md']) {
      const wrapper = mountWith(path)
      expect(wrapper.find('.file-preview').text()).toBe('')
      wrapper.unmount()
    }
  })
})
