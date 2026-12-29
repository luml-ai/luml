const MAX_SIDE = 320
const TIMEOUT_MS = 15_000

/** Draws a frame from the start of a recording, then releases the recording. */
export async function captureFrame(recording: Blob, signal: AbortSignal): Promise<string> {
  const video = document.createElement('video')
  const url = URL.createObjectURL(recording)
  try {
    await new Promise<void>((resolve, reject) => {
      const fail = () => reject(new Error('No video frame'))
      const timer = setTimeout(fail, TIMEOUT_MS)
      signal.addEventListener('abort', fail, { once: true })
      video.onerror = fail
      video.onloadedmetadata = () => {
        // The first frame is often black.
        video.currentTime = Math.min(0.1, video.duration / 2)
      }
      video.onseeked = () => {
        clearTimeout(timer)
        resolve()
      }
      video.muted = true
      video.playsInline = true
      video.preload = 'auto'
      video.src = url
    })
    const { videoWidth: width, videoHeight: height } = video
    const context = document.createElement('canvas').getContext('2d')
    if (!width || !height || !context) throw new Error('No video frame')
    const scale = Math.min(1, MAX_SIDE / Math.max(width, height))
    const { canvas } = context
    canvas.width = Math.max(1, Math.round(width * scale))
    canvas.height = Math.max(1, Math.round(height * scale))
    context.drawImage(video, 0, 0, canvas.width, canvas.height)
    return canvas.toDataURL('image/jpeg', 0.8)
  } finally {
    video.onerror = null
    video.removeAttribute('src')
    video.load()
    URL.revokeObjectURL(url)
  }
}
