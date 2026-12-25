import axios from 'axios'

export async function deleteFileFromBucket(url: string): Promise<boolean> {
  try {
    const response = await axios.delete(url)
    return (response.status >= 200 && response.status < 300) || response.status === 404
  } catch (error) {
    return (error as { response?: { status?: unknown } } | null)?.response?.status === 404
  }
}
