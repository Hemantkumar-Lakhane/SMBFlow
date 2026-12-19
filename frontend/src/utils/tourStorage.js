/**
 * User-scoped onboarding tour persistence utilities.
 * Stores completion/skip status per user ID in localStorage with an in-memory fallback
 * for restricted browser storage environments.
 */

export const TOUR_STORAGE_PREFIX = 'smbflow_tour_v1:'

const memoryFallback = new Map()

function resolveStorage(customStorage) {
  if (customStorage) return customStorage
  if (typeof window !== 'undefined' && window.localStorage) {
    return window.localStorage
  }
  return null
}

export function getTourStorageKey(userId) {
  if (!userId) return null
  return `${TOUR_STORAGE_PREFIX}${String(userId)}`
}

export function readTourStatus(userId, customStorage) {
  const key = getTourStorageKey(userId)
  if (!key) return null

  const storage = resolveStorage(customStorage)
  if (storage) {
    try {
      const val = storage.getItem(key)
      if (val === 'completed' || val === 'skipped') return val
      if (val === null || val === undefined) {
        return memoryFallback.get(key) || null
      }
      return null
    } catch (_) {
      return memoryFallback.get(key) || null
    }
  }
  return memoryFallback.get(key) || null
}

export function writeTourStatus(userId, status, customStorage) {
  const key = getTourStorageKey(userId)
  if (!key) return false
  if (status !== 'completed' && status !== 'skipped') return false

  memoryFallback.set(key, status)
  const storage = resolveStorage(customStorage)
  if (storage) {
    try {
      storage.setItem(key, status)
      return true
    } catch (_) {
      return false
    }
  }
  return false
}

export function clearTourStatus(userId, customStorage) {
  const key = getTourStorageKey(userId)
  if (!key) return

  memoryFallback.delete(key)
  const storage = resolveStorage(customStorage)
  if (storage) {
    try {
      storage.removeItem(key)
    } catch (_) {}
  }
}
