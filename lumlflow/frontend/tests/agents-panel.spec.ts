import { beforeEach, describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'

import type { AgentHarness } from '@/flow/api/types'
import AgentsPanel from '@/components/notebooks/AgentsPanel.vue'

const CLAUDE_HARNESS: AgentHarness = {
  id: 'claude-code',
  display_name: 'Claude Code',
  state: 'not set up',
  config_path: '/home/dana/.claude.json',
  snippet: '{"mcpServers":{"lumlflow":{"command":"lumlflow","args":["mcp"]}}}',
  can_setup: true,
  action: 'setup',
  consent_required: true,
  consent_prompt: 'Allow lumlflow to update /home/dana/.claude.json and keep its entry current?',
  post_write_hint: 'approve the server when Claude Code asks',
  shell: true,
  shell_hint: 'also works without setup: run `lumlflow guide` in it',
  error: null,
}

function agentHarness(overrides: Partial<AgentHarness>): AgentHarness {
  return { ...CLAUDE_HARNESS, ...overrides }
}

beforeEach(() => {
  document.body.innerHTML = ''
})

describe('the Agents panel', () => {
  function panelButton(wrapper: ReturnType<typeof mount>, label: string) {
    const found = wrapper.findAll('button').find((candidate) => candidate.text() === label)
    expect(found, `no button labelled "${label}"`).toBeTruthy()
    return found!
  }

  function overlayButton(label: string): HTMLButtonElement {
    const found = [...document.body.querySelectorAll<HTMLButtonElement>('button')].find(
      (candidate) => candidate.textContent?.trim() === label,
    )
    expect(found, `no overlay button labelled "${label}"`).toBeTruthy()
    return found!
  }

  it('tags a harness with an agent connected through it', () => {
    const wrapper = mount(AgentsPanel, {
      props: {
        harnesses: [CLAUDE_HARNESS, agentHarness({ id: 'codex', display_name: 'Codex CLI' })],
        connectedIds: ['claude-code'],
      },
    })

    const tags = wrapper.findAll('[data-test="harness-connected"]')
    expect(tags).toHaveLength(1)
    expect(tags[0]?.text()).toBe('Connected')
    expect(wrapper.text()).toContain('not set up')
    wrapper.unmount()
  })

  it('tags no harness when nothing is connected', () => {
    const wrapper = mount(AgentsPanel, { props: { harnesses: [CLAUDE_HARNESS] } })

    expect(wrapper.find('[data-test="harness-connected"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('selects harnesses, names the config in consent, and waits for approval', async () => {
    const wrapper = mount(AgentsPanel, { props: { harnesses: [CLAUDE_HARNESS] } })

    expect(wrapper.text()).toContain('Claude Code')
    expect(wrapper.text()).toContain('not set up')
    expect(wrapper.text()).toContain('lumlflow guide')

    await wrapper.get('input[type="checkbox"]').setValue(true)
    await panelButton(wrapper, 'Set up').trigger('click')
    await nextTick()

    expect(document.body.textContent).toContain('/home/dana/.claude.json')
    overlayButton('Not now').click()
    await nextTick()
    expect(wrapper.emitted('setup')).toBeUndefined()

    await panelButton(wrapper, 'Set up').trigger('click')
    await nextTick()
    overlayButton('Allow and set up').click()
    await nextTick()

    expect(wrapper.emitted('setup')).toEqual([[['claude-code'], true]])
    wrapper.unmount()
  })

  it('offers state-specific actions and manual repair details', async () => {
    const wrapper = mount(AgentsPanel, {
      props: {
        harnesses: [
          agentHarness({
            id: 'cursor',
            display_name: 'Cursor',
            state: 'out of date',
            action: 'update',
            consent_required: false,
            consent_prompt: null,
            error: 'the config does not parse',
          }),
          agentHarness({
            id: 'jetbrains-ai',
            display_name: 'JetBrains AI',
            can_setup: false,
            action: null,
            config_path: 'Settings > Tools > AI Assistant > MCP',
            shell: false,
            shell_hint: null,
          }),
          agentHarness({
            state: 'set up',
            action: null,
            consent_required: false,
            consent_prompt: null,
          }),
        ],
      },
    })

    expect(wrapper.findAll('input[type="checkbox"]')).toHaveLength(0)
    expect(wrapper.text()).toContain('the config does not parse')
    expect(wrapper.text()).toContain('Settings > Tools > AI Assistant > MCP')
    expect(wrapper.text()).toContain('mcpServers')
    expect(
      wrapper.findAll('button').filter((candidate) => candidate.text() === 'Set up'),
    ).toHaveLength(0)

    await panelButton(wrapper, 'Update').trigger('click')
    await panelButton(wrapper, 'Remove').trigger('click')

    expect(wrapper.emitted('update')).toEqual([['cursor', false]])
    expect(wrapper.emitted('remove')).toEqual([['claude-code']])
    wrapper.unmount()
  })
  it('asks for consent before updating an entry set up outside this Flow', async () => {
    const elsewhere = agentHarness({
      state: 'set up for another lumlflow',
      action: 'update',
      command: '/work/.venv/bin/lumlflow',
      other_build: { path: '/opt/conda/bin/lumlflow', version: '0.2.0' },
    })
    const wrapper = mount(AgentsPanel, { props: { harnesses: [elsewhere] } })

    expect(wrapper.get('[data-test="other-build"]').text().replace(/\s+/g, ' ')).toBe(
      'Runs /opt/conda/bin/lumlflow (0.2.0). Update points it to /work/.venv/bin/lumlflow.',
    )

    await panelButton(wrapper, 'Update').trigger('click')
    await nextTick()

    expect(wrapper.emitted('update')).toBeUndefined()
    expect(document.body.textContent).toContain('/home/dana/.claude.json')
    overlayButton('Not now').click()
    await nextTick()
    expect(wrapper.emitted('update')).toBeUndefined()

    await panelButton(wrapper, 'Update').trigger('click')
    await nextTick()
    overlayButton('Allow and update').click()
    await nextTick()

    expect(wrapper.emitted('update')).toEqual([['claude-code', true]])
    wrapper.unmount()
  })

  it('updates without asking once consent is stored', async () => {
    const wrapper = mount(AgentsPanel, {
      props: {
        harnesses: [
          agentHarness({
            state: 'set up for another lumlflow',
            action: 'update',
            consent_required: false,
            consent_prompt: null,
          }),
        ],
      },
    })

    await panelButton(wrapper, 'Update').trigger('click')
    await nextTick()

    expect(wrapper.emitted('update')).toEqual([['claude-code', false]])
    expect(document.body.textContent).not.toContain('Allow and update')
    wrapper.unmount()
  })
})
