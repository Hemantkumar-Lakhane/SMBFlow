/**
 * Persistent AI Assistant Chat History Store
 * Preserves full conversation threads and inline workflow deliverables in localStorage
 * and notifies the Sidebar Recents list on updates.
 */

const MAX_SESSIONS = 25

export function omitEmbeddedImageData(value) {
  if (Array.isArray(value)) return value.map(omitEmbeddedImageData)
  if (!value || typeof value !== 'object') {
    return typeof value === 'string' && value.startsWith('data:image/') ? null : value
  }
  return Object.fromEntries(Object.entries(value).map(([key, child]) => [key, omitEmbeddedImageData(child)]))
}

function sessionsKey(userId) {
  return `smbflow_copilot_sessions_${userId || 'default'}`
}

function activeSessionKey(userId) {
  return `smbflow_copilot_active_session_${userId || 'default'}`
}

export function deriveChatTitle(messages = []) {
  const firstUser = messages.find(m => m.role === 'user' && m.content)
  if (!firstUser) return 'New Chat'
  const raw = String(firstUser.content).replace(/\s+/g, ' ').trim()
  if (raw.length <= 36) return raw
  return `${raw.slice(0, 34).trim()}...`
}

export function getChatSessions(userId) {
  try {
    const raw = localStorage.getItem(sessionsKey(userId))
    const parsed = raw ? JSON.parse(raw) : []
    if (!Array.isArray(parsed)) return []
    return parsed.sort((a, b) => new Date(b.updatedAt || 0) - new Date(a.updatedAt || 0))
  } catch {
    return []
  }
}

export function getChatSessionById(userId, sessionId) {
  if (!sessionId) return null
  return getChatSessions(userId).find(s => s.id === sessionId) || null
}

export function getActiveSessionId(userId) {
  try {
    return localStorage.getItem(activeSessionKey(userId)) || null
  } catch {
    return null
  }
}

export function setActiveSessionId(userId, sessionId) {
  try {
    if (sessionId) {
      localStorage.setItem(activeSessionKey(userId), sessionId)
    } else {
      localStorage.removeItem(activeSessionKey(userId))
    }
    window.dispatchEvent(new CustomEvent('smbflow_chat_sessions_updated'))
  } catch {
    // ignore storage quota errors
  }
}

export function saveChatSession(userId, session) {
  if (!session?.id) return
  try {
    const existing = getChatSessions(userId).filter(s => s.id !== session.id)
    const updated = [
      {
        id: session.id,
        title: session.title || deriveChatTitle(session.messages),
        updatedAt: session.updatedAt || new Date().toISOString(),
        // Campaign images live in the campaign API. Keep chat history small and
        // rehydrate them by run ID when the chat card is reopened.
        messages: omitEmbeddedImageData(session.messages || []),
      },
      ...existing,
    ].slice(0, MAX_SESSIONS)
    localStorage.setItem(sessionsKey(userId), JSON.stringify(updated))
    localStorage.setItem(activeSessionKey(userId), session.id)
    window.dispatchEvent(new CustomEvent('smbflow_chat_sessions_updated'))
  } catch {
    // ignore storage quota errors
  }
}

export function deleteChatSession(userId, sessionId) {
  try {
    const remaining = getChatSessions(userId).filter(s => s.id !== sessionId)
    localStorage.setItem(sessionsKey(userId), JSON.stringify(remaining))
    if (getActiveSessionId(userId) === sessionId) {
      localStorage.removeItem(activeSessionKey(userId))
    }
    window.dispatchEvent(new CustomEvent('smbflow_chat_sessions_updated'))
  } catch {
    // ignore
  }
}
