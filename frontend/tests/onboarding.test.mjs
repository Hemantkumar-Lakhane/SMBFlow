import test from 'node:test'
import assert from 'node:assert/strict'
import {
  OWNER_TOUR_STEPS,
  ADMIN_TOUR_STEPS,
  getTourStepsForRole,
} from '../src/config/tourSteps.js'
import {
  TOUR_STORAGE_PREFIX,
  getTourStorageKey,
  readTourStatus,
  writeTourStatus,
  clearTourStatus,
} from '../src/utils/tourStorage.js'

function createMemoryStorage() {
  const map = new Map()
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
  }
}

test('role-based tour steps are distinct, non-empty, and use data-tour selectors', () => {
  assert.ok(OWNER_TOUR_STEPS.length >= 6)
  assert.ok(ADMIN_TOUR_STEPS.length >= 5)
  assert.deepEqual(getTourStepsForRole(false), OWNER_TOUR_STEPS)
  assert.deepEqual(getTourStepsForRole(true), ADMIN_TOUR_STEPS)

  for (const steps of [OWNER_TOUR_STEPS, ADMIN_TOUR_STEPS]) {
    const ids = new Set()
    for (const step of steps) {
      assert.ok(step.id && !ids.has(step.id), `duplicate or empty id: ${step.id}`)
      ids.add(step.id)
      assert.match(step.target, /^\[data-tour="[^"]+"\]$/)
      assert.ok(step.title.length > 0)
      assert.ok(step.description.length > 0)
    }
  }
})

test('user-specific persistence isolates multiple accounts on the same browser', () => {
  const storage = createMemoryStorage()

  assert.equal(getTourStorageKey('user-1'), `${TOUR_STORAGE_PREFIX}user-1`)
  assert.equal(readTourStatus('user-1', storage), null)
  assert.equal(readTourStatus('user-2', storage), null)

  writeTourStatus('user-1', 'completed', storage)
  assert.equal(readTourStatus('user-1', storage), 'completed')
  assert.equal(readTourStatus('user-2', storage), null)

  writeTourStatus('user-2', 'skipped', storage)
  assert.equal(readTourStatus('user-1', storage), 'completed')
  assert.equal(readTourStatus('user-2', storage), 'skipped')

  clearTourStatus('user-1', storage)
  assert.equal(readTourStatus('user-1', storage), null)
  assert.equal(readTourStatus('user-2', storage), 'skipped')
})

test('persistence falls back safely when browser storage throws', () => {
  const brokenStorage = {
    getItem: () => { throw new Error('SecurityError') },
    setItem: () => { throw new Error('QuotaExceededError') },
    removeItem: () => { throw new Error('SecurityError') },
  }

  clearTourStatus('restricted-user', brokenStorage)
  assert.equal(readTourStatus('restricted-user', brokenStorage), null)

  const ok = writeTourStatus('restricted-user', 'completed', brokenStorage)
  assert.equal(ok, false)
  assert.equal(readTourStatus('restricted-user', brokenStorage), 'completed')

  clearTourStatus('restricted-user', brokenStorage)
  assert.equal(readTourStatus('restricted-user', brokenStorage), null)
})
