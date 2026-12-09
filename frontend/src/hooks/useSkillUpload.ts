import axios from 'axios'
import { ref } from 'vue'
import { api } from '@/lib/api'
import type { Skill, SkillArtifactIn, SkillVersion } from '@/lib/api/organization-skills/interfaces'
import { TarHandler } from '@/lib/tar-handler/TarHandler'
import { getSha256 } from '@/helpers/helpers'

export class NotSkillArtifactError extends Error {
  constructor() {
    super('The file is not a skill artifact')
    this.name = 'NotSkillArtifactError'
  }
}

export interface SkillArtifactFile {
  payload: SkillArtifactIn
  buffer: ArrayBuffer
}

/** Reads a chosen `.luml` file; the platform checks the rest when the artifact is created. */
export async function readSkillArtifact(file: File): Promise<SkillArtifactFile> {
  const buffer = await file.arrayBuffer()
  let manifest: Record<string, unknown> | undefined
  let fileIndex: Map<string, [number, number]>
  try {
    const handler = new TarHandler(buffer)
    fileIndex = handler.scan()
    manifest = handler.getManifest()
  } catch {
    throw new NotSkillArtifactError()
  }
  if (manifest?.artifact_type !== 'skill' || !fileIndex.has('skill/SKILL.md'))
    throw new NotSkillArtifactError()
  return {
    buffer,
    payload: {
      file_name: file.name,
      file_hash: await getSha256(buffer),
      file_index: Object.fromEntries(fileIndex),
      manifest,
      size: file.size,
      extra_values: {},
      type: 'skill',
    },
  }
}

/** Creates the skill or version, uploads its file, and removes what it created if that fails. */
export function useSkillUpload() {
  const progress = ref<number | null>(null)

  async function put(url: string, buffer: ArrayBuffer): Promise<void> {
    progress.value = 0
    try {
      await axios.put(url, buffer, {
        headers: { 'Content-Type': 'application/octet-stream', 'x-ms-blob-type': 'BlockBlob' },
        onUploadProgress: (event) => {
          if (event.total) progress.value = Math.round((event.loaded * 100) / event.total)
        },
      })
    } finally {
      progress.value = null
    }
  }

  async function addSkill(organizationId: string, file: SkillArtifactFile): Promise<Skill> {
    const created = await api.organizationSkills.create(organizationId, file.payload)
    try {
      await put(created.upload_details.url, file.buffer)
      await api.organizationSkills.updateVersion(
        organizationId,
        created.skill.id,
        created.version.id,
        { status: 'uploaded' },
      )
    } catch (error) {
      await api.organizationSkills.delete(organizationId, created.skill.id).catch(() => undefined)
      throw error
    }
    return created.skill
  }

  async function addVersion(
    organizationId: string,
    skillId: string,
    file: SkillArtifactFile,
  ): Promise<SkillVersion> {
    const created = await api.organizationSkills.createVersion(
      organizationId,
      skillId,
      file.payload,
    )
    try {
      await put(created.upload_details.url, file.buffer)
      return await api.organizationSkills.updateVersion(
        organizationId,
        skillId,
        created.version.id,
        { status: 'uploaded' },
      )
    } catch (error) {
      await api.organizationSkills
        .deleteVersions(organizationId, skillId, [created.version.id])
        .catch(() => undefined)
      throw error
    }
  }

  return { progress, addSkill, addVersion }
}
