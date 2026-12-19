export function createEventCampaignService(api) {
  const base = '/workflows/event-social-campaign'
  return {
    getSettings: () => api.get(`${base}/settings`),
    saveSettings: (body) => api.put(`${base}/settings`, body),
    findEvents: (body) => api.post(`${base}/events`, body, { timeout: 120000 }),
    run: (body) => api.post(`${base}/run`, body, { timeout: 120000 }),
    listRuns: () => api.get(`${base}/runs`),
    getRun: (id) => api.get(`${base}/runs/${encodeURIComponent(id)}`),
    generateMedia: (runId, postId) => api.post(`${base}/runs/${encodeURIComponent(runId)}/posts/${encodeURIComponent(postId)}/generate-media`),
    mediaStatus: (runId, mediaId) => api.get(`${base}/media/${encodeURIComponent(runId)}/${encodeURIComponent(mediaId)}/status`),
    videoUrl: (runId, videoId) => `/workflows/event-social-campaign/media/${encodeURIComponent(runId)}/videos/${encodeURIComponent(videoId)}`,
    getVideo: (runId, videoId) => api.getBlob(`/workflows/event-social-campaign/media/${encodeURIComponent(runId)}/videos/${encodeURIComponent(videoId)}`),
    reviewPost: (runId, postId, body) => api.post(`${base}/runs/${encodeURIComponent(runId)}/posts/${encodeURIComponent(postId)}/review`, body),
  }
}
