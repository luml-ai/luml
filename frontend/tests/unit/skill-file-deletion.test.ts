import axios from 'axios'
import { afterEach, assert, expect, it, vi } from 'vitest'
import { useDeleteSkillVersions } from '@/hooks/useDeleteSkillVersions'
import { api } from '@/lib/api'
import { AgentsApi } from '@/lib/api/agents'
import { OrganizationSkillsApi } from '@/lib/api/organization-skills'
import { SkillFileDeletionError } from '@/lib/api/organization-skills/delete-files'
import { sceneOwnSkills } from '@/stories/skills/fixtures'

const { confirm, toast } = vi.hoisted(() => ({ confirm: vi.fn(), toast: vi.fn() }))
vi.mock('@luml/lui', () => ({
  useConfirm: () => ({ require: confirm }),
  useToast: () => ({ add: toast }),
}))

const organization = '/v1/organizations/org'
const agent = `${organization}/agents/agent`
const scope = { organizationId: 'org' }
const first = { artifact_id: 'a', name: 'review', url: 'https://bucket/a?delete' }
const second = { artifact_id: 'b', name: 'review', url: 'https://bucket/b?delete' }

afterEach(() => {
  vi.restoreAllMocks()
})

it.each([
  [undefined, `${organization}/skills/skill`],
  ['agent', `${agent}/own-skills/skill`],
] as const)(
  'deletes files directly before confirming deletion of %s skills',
  async (agentId, path) => {
    const platform = axios.create()
    const request = vi.spyOn(platform, 'post').mockResolvedValue({ data: [first, second] })
    const bucket = vi
      .spyOn(axios, 'delete')
      .mockResolvedValueOnce({ status: 204 })
      .mockRejectedValueOnce({ response: { status: 404 } })
    const finish = vi.spyOn(platform, 'delete').mockResolvedValue({})

    await new OrganizationSkillsApi(platform).delete({ ...scope, agentId }, 'skill')

    expect(request).toHaveBeenCalledWith(`${path}/delete-urls`, null, undefined)
    expect(bucket.mock.calls).toEqual([[first.url], [second.url]])
    expect(bucket).toHaveBeenCalledBefore(finish)
    expect(finish).toHaveBeenCalledExactlyOnceWith(path, {
      data: { deleted: ['a', 'b'], failed: [] },
    })
  },
)

it('reports failed files alongside confirmed versions and keeps the filters on both calls', async () => {
  const platform = axios.create()
  const request = vi.spyOn(platform, 'post').mockResolvedValue({ data: [first, second] })
  vi.spyOn(axios, 'delete')
    .mockResolvedValueOnce({ status: 202 })
    .mockRejectedValueOnce(new Error())
  const finish = vi.spyOn(platform, 'delete').mockResolvedValue({})
  const versions = ['one', 'two']
  const path = `${agent}/own-skills/skill/versions`

  await expect(
    new OrganizationSkillsApi(platform).deleteVersions(
      { ...scope, agentId: 'agent' },
      'skill',
      versions,
    ),
  ).rejects.toMatchObject({ deleted: ['a'] })

  const query = { params: { version_ids: versions }, paramsSerializer: expect.any(Function) }
  expect(request).toHaveBeenCalledWith(`${path}/delete-urls`, null, query)
  expect(finish).toHaveBeenCalledExactlyOnceWith(path, {
    ...query,
    data: { deleted: ['a'], failed: ['b'] },
  })
})

it('reports a bucket failure when deleting an agent and retries with fresh URLs', async () => {
  const platform = axios.create()
  const request = vi.spyOn(platform, 'post').mockResolvedValue({ data: [first] })
  vi.spyOn(axios, 'delete')
    .mockResolvedValueOnce({ status: 403 })
    .mockResolvedValueOnce({ status: 204 })
  const finish = vi.spyOn(platform, 'delete').mockResolvedValue({})
  const agents = new AgentsApi(platform)

  await expect(agents.delete('org', 'agent')).rejects.toThrow(SkillFileDeletionError)
  expect(finish).toHaveBeenCalledWith(agent, { data: { deleted: [], failed: ['a'] } })
  await agents.delete('org', 'agent')
  expect(request).toHaveBeenCalledWith(`${agent}/delete-urls`, null, undefined)
  expect(request).toHaveBeenCalledTimes(2)
  expect(finish).toHaveBeenLastCalledWith(agent, { data: { deleted: ['a'], failed: [] } })
})

it('does not contact the bucket if signing fails or an agent owns no files', async () => {
  const platform = axios.create()
  vi.spyOn(platform, 'post')
    .mockRejectedValueOnce(new Error('Forbidden'))
    .mockResolvedValueOnce({ data: [] })
  const bucket = vi.spyOn(axios, 'delete')
  const finish = vi.spyOn(platform, 'delete').mockResolvedValue({})
  const agents = new AgentsApi(platform)

  await expect(agents.delete('org', 'agent')).rejects.toThrow('Forbidden')
  expect(finish).not.toHaveBeenCalled()
  await agents.delete('org', 'agent')
  expect(finish).toHaveBeenCalledExactlyOnceWith(agent, { data: { deleted: [], failed: [] } })
  expect(bucket).not.toHaveBeenCalled()
})

it('removes just the confirmed versions from the selection and shows the failure', async () => {
  const [record] = sceneOwnSkills()
  assert.isDefined(record)
  const skill = { ...record.skill, total_versions: 2, latest_version: 2, agents: [] }
  const versions = record.versions.map((version) => ({ ...version, used_by: [] }))
  const [removed] = versions
  assert.isDefined(removed)
  vi.spyOn(api.organizationSkills, 'deleteVersions').mockRejectedValue(
    new SkillFileDeletionError([removed.artifact.id]),
  )
  const deleted = vi.fn()
  const { requestDelete } = useDeleteSkillVersions({ deleted, openSkillSettings: vi.fn() })
  requestDelete(scope, skill, versions)

  const [dialog] = confirm.mock.calls
  assert.isDefined(dialog)
  await dialog[0].accept()

  expect(deleted).toHaveBeenCalledExactlyOnceWith([removed.id])
  expect(toast).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ severity: 'error' }))
})
