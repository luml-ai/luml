// @vitest-environment node
import axios from 'axios'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api'
import type {
  SkillCreated,
  SkillVersion,
  SkillVersionCreated,
} from '@/lib/api/organization-skills/interfaces'
import { NotSkillArtifactError, readSkillArtifact, useSkillUpload } from '../useSkillUpload'
import { featureReviewArchive, notASkillArchive, skillArchive } from '@/stories/skills/fixtures'
import { skillMembers } from '@/stories/registry/fixtures'

const upload = {
  url: 'https://bucket.test/put',
  multipart: false,
  bucket_location: 'x',
  bucket_secret_id: 'b',
}
const version = { id: 'v1', skill_id: 'skill' } as SkillVersion
const created = { skill: { id: 'skill' }, version, upload_details: upload } as SkillCreated

afterEach(() => {
  vi.restoreAllMocks()
})

describe('readSkillArtifact', () => {
  it('reads the manifest and the members of a skill artifact', async () => {
    const { payload } = await readSkillArtifact(featureReviewArchive())
    expect(payload.manifest).toMatchObject({ artifact_type: 'skill', name: 'feature-review' })
    expect(Object.keys(payload.file_index)).toEqual(Object.keys(skillMembers))
    expect(payload).toMatchObject({
      file_name: 'feature-review.luml',
      type: 'skill',
      extra_values: {},
    })
    expect(payload.file_hash).toMatch(/^[0-9a-f]{64}$/)
  })

  it('refuses a file that is not a skill artifact', async () => {
    await expect(readSkillArtifact(notASkillArchive())).rejects.toBeInstanceOf(
      NotSkillArtifactError,
    )
    const model = skillArchive(
      { 'manifest.json': JSON.stringify({ artifact_type: 'model' }), 'skill/SKILL.md': '' },
      'model.luml',
    )
    await expect(readSkillArtifact(model)).rejects.toBeInstanceOf(NotSkillArtifactError)
  })
})

describe('useSkillUpload', () => {
  const scope = { organizationId: 'org' }

  it('creates the skill, uploads the file and marks the version uploaded', async () => {
    vi.spyOn(api.organizationSkills, 'create').mockResolvedValue(created)
    const put = vi.spyOn(axios, 'put').mockResolvedValue({})
    const update = vi.spyOn(api.organizationSkills, 'updateVersion').mockResolvedValue(version)
    const file = await readSkillArtifact(featureReviewArchive())
    await useSkillUpload().addSkill(scope, file)
    expect(put).toHaveBeenCalledWith(upload.url, file.buffer, expect.any(Object))
    expect(update).toHaveBeenCalledWith(scope, 'skill', 'v1', { status: 'uploaded' })
  })

  it('deletes the new skill when its upload fails', async () => {
    vi.spyOn(api.organizationSkills, 'create').mockResolvedValue(created)
    vi.spyOn(axios, 'put').mockRejectedValue(new Error('Network down'))
    const update = vi.spyOn(api.organizationSkills, 'updateVersion')
    const remove = vi.spyOn(api.organizationSkills, 'delete').mockResolvedValue()
    const file = await readSkillArtifact(featureReviewArchive())
    await expect(useSkillUpload().addSkill(scope, file)).rejects.toThrow('Network down')
    expect(remove).toHaveBeenCalledWith(scope, 'skill')
    expect(update).not.toHaveBeenCalled()
  })

  it('deletes only the new version when confirming its upload fails', async () => {
    vi.spyOn(api.organizationSkills, 'createVersion').mockResolvedValue({
      version,
      upload_details: upload,
    } as SkillVersionCreated)
    vi.spyOn(axios, 'put').mockResolvedValue({})
    vi.spyOn(api.organizationSkills, 'updateVersion').mockRejectedValue(new Error('Gone'))
    const removeVersions = vi.spyOn(api.organizationSkills, 'deleteVersions').mockResolvedValue()
    const removeSkill = vi.spyOn(api.organizationSkills, 'delete')
    const file = await readSkillArtifact(featureReviewArchive())
    await expect(useSkillUpload().addVersion(scope, 'skill', file)).rejects.toThrow('Gone')
    expect(removeVersions).toHaveBeenCalledWith(scope, 'skill', ['v1'])
    expect(removeSkill).not.toHaveBeenCalled()
  })
})
