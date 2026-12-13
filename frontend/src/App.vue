<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { api } from './api'
import EventsModal from './components/EventsModal.vue'
import GuestRequestModal from './components/GuestRequestModal.vue'
import ReviewQueueModal from './components/ReviewQueueModal.vue'
import RoomCard from './components/RoomCard.vue'
import RoomSheet from './components/RoomSheet.vue'
import type {
  BookingEvent,
  GuestRequest,
  Room,
  RoomStatus,
  Task,
  TaskKind,
} from './types'

const rooms = ref<Room[]>([])
const cleaners = ref<string[]>([])
const reviewQueue = ref<GuestRequest[]>([])
const recentEvents = ref<BookingEvent[]>([])

const loading = ref(true)
const loadError = ref<string | null>(null)
const actionBusy = ref(false)

const mobileFilter = ref<'all' | RoomStatus>('all')
const cleanerFilter = ref<string>('all')
const selectedRoomNumber = ref<string | null>(null)
const guestModalOpen = ref(false)
const reviewModalOpen = ref(false)
const eventsModalOpen = ref(false)

const toastMessage = ref<string | null>(null)
let toastTimer: number | undefined

function showToast(msg: string) {
  toastMessage.value = msg
  window.clearTimeout(toastTimer)
  toastTimer = window.setTimeout(() => {
    toastMessage.value = null
  }, 3200)
}

function sortRooms(list: Room[]): Room[] {
  return [...list].sort((a, b) => {
    if (a.arriving_today !== b.arriving_today) {
      return a.arriving_today ? -1 : 1
    }
    return a.room_number.localeCompare(b.room_number)
  })
}

function upsertRoom(updated: Room) {
  const next = rooms.value.map((r) =>
    r.room_number === updated.room_number ? updated : r,
  )
  rooms.value = sortRooms(next)
}

const selectedRoom = computed(
  () => rooms.value.find((r) => r.room_number === selectedRoomNumber.value) ?? null,
)

const filteredRooms = computed(() => {
  if (cleanerFilter.value === 'all') return rooms.value
  if (cleanerFilter.value === 'unassigned') {
    return rooms.value.filter((r) => !r.assigned_cleaner)
  }
  return rooms.value.filter((r) => r.assigned_cleaner === cleanerFilter.value)
})

const occupiedRooms = computed(() =>
  filteredRooms.value.filter((r) => r.status === 'occupied'),
)
const dirtyRooms = computed(() =>
  filteredRooms.value.filter((r) => r.status === 'dirty'),
)
const readyRooms = computed(() =>
  filteredRooms.value.filter((r) => r.status === 'ready'),
)

function cleanerRoomCount(name: string): number {
  if (name === 'unassigned') {
    return rooms.value.filter((r) => !r.assigned_cleaner).length
  }
  return rooms.value.filter((r) => r.assigned_cleaner === name).length
}

const columns = computed<
  Array<{
    status: RoomStatus
    title: string
    emptyText: string
    items: Room[]
  }>
>(() => [
  {
    status: 'occupied',
    title: 'Occupied',
    emptyText: 'No occupied rooms right now.',
    items: occupiedRooms.value,
  },
  {
    status: 'dirty',
    title: 'Dirty',
    emptyText: 'All rooms are clean.',
    items: dirtyRooms.value,
  },
  {
    status: 'ready',
    title: 'Ready',
    emptyText: 'No ready rooms available.',
    items: readyRooms.value,
  },
])

const visibleColumns = computed(() => {
  if (mobileFilter.value === 'all') return columns.value
  return columns.value.filter((c) => c.status === mobileFilter.value)
})

async function fetchBoard(silent = false) {
  if (!silent) {
    loading.value = true
  }
  loadError.value = null
  try {
    const data = await api.getBoard()
    rooms.value = sortRooms(data.rooms)
    cleaners.value = data.cleaners
    reviewQueue.value = data.review_queue
    recentEvents.value = data.recent_events
  } catch (err) {
    loadError.value =
      err instanceof Error ? err.message : 'Unable to reach housekeeping server.'
  } finally {
    loading.value = false
  }
}

async function runRoomMutation(fn: () => Promise<Room>, successToast: string) {
  actionBusy.value = true
  loadError.value = null
  try {
    const updated = await fn()
    upsertRoom(updated)
    showToast(successToast)
  } catch (err) {
    const msg = err instanceof Error ? err.message : 'Action failed.'
    showToast(msg)
  } finally {
    actionBusy.value = false
  }
}

function handleAssignCleaner(roomNumber: string, cleaner: string | null) {
  runRoomMutation(
    () => api.assignCleaner(roomNumber, cleaner),
    cleaner
      ? `Assigned ${cleaner} to Room ${roomNumber}`
      : `Cleared cleaner on Room ${roomNumber}`,
  )
}

function handleCheckout(roomNumber: string) {
  runRoomMutation(
    () => api.checkoutRoom(roomNumber),
    `Room ${roomNumber} checked out · cleaning task created`,
  )
}

function handleMarkCleaned(roomNumber: string) {
  runRoomMutation(
    () => api.markRoomCleaned(roomNumber),
    `Room ${roomNumber} marked ready`,
  )
}

function handleCheckin(roomNumber: string, guestName: string) {
  runRoomMutation(
    () => api.checkinRoom(roomNumber, guestName),
    `Guest checked into Room ${roomNumber}`,
  )
}

function handleToggleTask(task: Task) {
  const nextStatus = task.status === 'done' ? 'open' : 'done'
  const prevStatus = selectedRoom.value?.status
  actionBusy.value = true
  api
    .updateTaskStatus(task.id, nextStatus)
    .then((updated) => {
      upsertRoom(updated)
      if (prevStatus === 'dirty' && updated.status === 'ready') {
        showToast(`Cleaning complete · Room ${updated.room_number} is now Ready`)
      } else {
        showToast(nextStatus === 'done' ? 'Task completed' : 'Task reopened')
      }
    })
    .catch((err) => {
      showToast(err instanceof Error ? err.message : 'Could not update task.')
    })
    .finally(() => {
      actionBusy.value = false
    })
}

function handleAddTask(
  roomNumber: string,
  payload: { kind: TaskKind; title: string },
) {
  runRoomMutation(
    () => api.createTask(roomNumber, payload),
    `Added to Room ${roomNumber}`,
  )
}

async function handleGuestSubmitted(result: GuestRequest) {
  await fetchBoard(true)
  if (result.status === 'applied') {
    showToast(`Added request to Room ${result.room_number}`)
  } else {
    showToast('Request queued for staff review')
  }
}

async function handleReviewResolved(msg: string) {
  await fetchBoard(true)
  showToast(msg)
}

async function handleEventsProcessed(results: BookingEvent[]) {
  await fetchBoard(true)
  const applied = results.filter((r) => r.outcome === 'applied').length
  showToast(`Processed ${results.length} events (${applied} applied)`)
}

async function handleResetDemo() {
  loading.value = true
  try {
    const data = await api.resetDemo()
    rooms.value = sortRooms(data.rooms)
    cleaners.value = data.cleaners
    reviewQueue.value = data.review_queue
    recentEvents.value = data.recent_events
    selectedRoomNumber.value = null
    cleanerFilter.value = 'all'
    mobileFilter.value = 'all'
    showToast('Demo board reset to initial 10 rooms')
  } catch (err) {
    showToast(err instanceof Error ? err.message : 'Reset failed.')
  } finally {
    loading.value = false
  }
}

function openRoomFromModal(roomNumber: string) {
  guestModalOpen.value = false
  selectedRoomNumber.value = roomNumber
}

function openReviewFromGuestModal() {
  guestModalOpen.value = false
  reviewModalOpen.value = true
}

let eventStream: EventSource | null = null

onMounted(() => {
  fetchBoard()
  if (typeof EventSource !== 'undefined') {
    eventStream = new EventSource('/api/board/stream')
    eventStream.onmessage = () => {
      fetchBoard(true)
    }
  }
})

onUnmounted(() => {
  eventStream?.close()
  eventStream = null
})
</script>

<template>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand">
        <div class="brand-mark">B</div>
        <div>
          <h1 class="brand-title">Butler Housekeeping</h1>
          <p class="brand-sub">
            {{ occupiedRooms.length }} occupied · {{ dirtyRooms.length }} dirty ·
            {{ readyRooms.length }} ready
          </p>
        </div>
      </div>

      <div class="topbar-actions">
        <button
          v-if="reviewQueue.length > 0"
          type="button"
          class="btn btn-review"
          @click="reviewModalOpen = true"
        >
          Needs Review ({{ reviewQueue.length }})
        </button>

        <button
          type="button"
          class="btn btn-primary"
          @click="guestModalOpen = true"
        >
          + Guest Request
        </button>

        <button
          type="button"
          class="btn"
          @click="eventsModalOpen = true"
        >
          PMS Events
        </button>

        <button
          type="button"
          class="btn btn-ghost btn-sm"
          title="Reset demo rooms"
          @click="handleResetDemo"
        >
          Reset
        </button>
      </div>
    </div>
  </header>

  <main class="main">
    <div v-if="loadError" class="error-banner" role="alert">
      <span>{{ loadError }}</span>
      <button type="button" class="btn btn-sm" @click="fetchBoard()">
        Retry
      </button>
    </div>

    <!-- Mobile-only segmented filter -->
    <div class="mobile-tabs" role="tablist" aria-label="Filter room status">
      <button
        type="button"
        class="tab-pill"
        :class="{ active: mobileFilter === 'all' }"
        @click="mobileFilter = 'all'"
      >
        All ({{ filteredRooms.length }})
      </button>
      <button
        type="button"
        class="tab-pill"
        :class="{ active: mobileFilter === 'dirty' }"
        @click="mobileFilter = 'dirty'"
      >
        Dirty ({{ dirtyRooms.length }})
      </button>
      <button
        type="button"
        class="tab-pill"
        :class="{ active: mobileFilter === 'occupied' }"
        @click="mobileFilter = 'occupied'"
      >
        Occupied ({{ occupiedRooms.length }})
      </button>
      <button
        type="button"
        class="tab-pill"
        :class="{ active: mobileFilter === 'ready' }"
        @click="mobileFilter = 'ready'"
      >
        Ready ({{ readyRooms.length }})
      </button>
    </div>

    <!-- Cleaner ("My Rooms") filter -->
    <div
      v-if="!loading && rooms.length > 0"
      class="cleaner-filter-bar"
      role="group"
      aria-label="Filter by cleaner"
    >
      <span class="cleaner-filter-label">Staff</span>
      <button
        type="button"
        class="tab-pill"
        :class="{ active: cleanerFilter === 'all' }"
        @click="cleanerFilter = 'all'"
      >
        All ({{ rooms.length }})
      </button>
      <button
        v-for="cleaner in cleaners"
        :key="cleaner"
        type="button"
        class="tab-pill"
        :class="{ active: cleanerFilter === cleaner }"
        @click="cleanerFilter = cleaner"
      >
        {{ cleaner }} ({{ cleanerRoomCount(cleaner) }})
      </button>
      <button
        type="button"
        class="tab-pill"
        :class="{ active: cleanerFilter === 'unassigned' }"
        @click="cleanerFilter = 'unassigned'"
      >
        Unassigned ({{ cleanerRoomCount('unassigned') }})
      </button>
    </div>

    <!-- Loading skeleton -->
    <div v-if="loading" class="board-grid">
      <section v-for="col in ['Occupied', 'Dirty', 'Ready']" :key="col" class="column">
        <div class="column-header">
          <h2 class="column-title">{{ col }}</h2>
        </div>
        <div class="room-list">
          <div class="skeleton-card" />
          <div class="skeleton-card" />
        </div>
      </section>
    </div>

    <!-- Room Board -->
    <div v-else class="board-grid">
      <section
        v-for="col in visibleColumns"
        :key="col.status"
        class="column"
      >
        <div class="column-header">
          <div class="column-title-wrap">
            <span class="status-dot" :class="col.status" />
            <h2 class="column-title">{{ col.title }}</h2>
          </div>
          <span class="column-count">{{ col.items.length }}</span>
        </div>

        <div v-if="col.items.length === 0" class="empty-column">
          {{ col.emptyText }}
        </div>

        <div v-else class="room-list">
          <RoomCard
            v-for="room in col.items"
            :key="room.room_number"
            :room="room"
            @select="selectedRoomNumber = $event.room_number"
          />
        </div>
      </section>
    </div>
  </main>

  <RoomSheet
    :room="selectedRoom"
    :cleaners="cleaners"
    :busy="actionBusy"
    @close="selectedRoomNumber = null"
    @assign-cleaner="handleAssignCleaner"
    @checkout="handleCheckout"
    @mark-cleaned="handleMarkCleaned"
    @checkin="handleCheckin"
    @toggle-task="handleToggleTask"
    @add-task="handleAddTask"
  />

  <GuestRequestModal
    :open="guestModalOpen"
    :rooms="rooms"
    @close="guestModalOpen = false"
    @submitted="handleGuestSubmitted"
    @open-room="openRoomFromModal"
    @open-review="openReviewFromGuestModal"
  />

  <ReviewQueueModal
    :open="reviewModalOpen"
    :items="reviewQueue"
    :rooms="rooms"
    @close="reviewModalOpen = false"
    @resolved="handleReviewResolved"
  />

  <EventsModal
    :open="eventsModalOpen"
    :recent-events="recentEvents"
    @close="eventsModalOpen = false"
    @processed="handleEventsProcessed"
  />

  <div v-if="toastMessage" class="toast" role="status" aria-live="polite">
    {{ toastMessage }}
  </div>
</template>
