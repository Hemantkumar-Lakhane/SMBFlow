export async function enqueueAndWaitForCampaignVideo(api, basePath, videoFormat, onProgress = () => {}) {
  const queued = await api.post(`${basePath}/generate-video`, { video_format: videoFormat })
  let progress = queued
  onProgress(progress)
  while (!['ready', 'failed'].includes(progress?.status)) {
    await new Promise(resolve => setTimeout(resolve, 1800))
    progress = await api.get(`${basePath}/video-status?video_format=${encodeURIComponent(videoFormat)}`)
    onProgress(progress)
  }
  if (progress.status === 'failed') throw new Error(progress.error || 'Campaign video rendering failed.')
  if (!progress.video_id) throw new Error('Video rendering finished without a downloadable video.')
  return progress
}
