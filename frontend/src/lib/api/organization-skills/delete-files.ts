import type { AxiosInstance, AxiosRequestConfig } from 'axios'
import { deleteFileFromBucket } from '@/lib/bucket-service/delete-file'
import type { ArtifactDeleteUrl } from '../artifacts/interfaces'

export class SkillFileDeletionError extends Error {
  constructor(readonly deleted: string[]) {
    super('Could not delete all skill files from the bucket. Retry the deletion.')
  }
}

export async function deleteSkillFiles(
  api: AxiosInstance,
  path: string,
  config?: AxiosRequestConfig,
): Promise<void> {
  const { data: urls } = await api.post<ArtifactDeleteUrl[]>(`${path}/delete-urls`, null, config)
  const outcomes = await Promise.all(urls.map(({ url }) => deleteFileFromBucket(url)))
  const deleted: string[] = []
  const failed: string[] = []
  urls.forEach(({ artifact_id }, index) => {
    if (outcomes[index]) deleted.push(artifact_id)
    else failed.push(artifact_id)
  })
  await api.delete(path, { ...config, data: { deleted, failed } })
  if (failed.length) throw new SkillFileDeletionError(deleted)
}
