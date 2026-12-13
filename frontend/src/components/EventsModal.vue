<script setup lang="ts">
import { ref } from 'vue'
import { api } from '../api'
import type { BookingEvent } from '../types'

defineProps<{
  open: boolean
  recentEvents: BookingEvent[]
}>()

const emit = defineEmits<{
  close: []
  processed: [results: BookingEvent[]]
}>()

const SAMPLE_JSONL = `{"event_id": "e1", "type": "checkout", "room": "101", "occurred_at": "2027-01-10T10:00:00Z"}
{"event_id": "e1", "type": "checkout", "room": "101", "occurred_at": "2027-01-10T10:00:00Z"}
{"event_id": "e2", "type": "checkin", "room": "102", "occurred_at": "2027-01-10T14:00:00Z"}
{"event_id": "e3", "type": "checkout", "room": "102", "occurred_at": "2027-01-10T09:00:00Z"}`

const jsonlText = ref(SAMPLE_JSONL)
const submitting = ref(false)
const error = ref<string | null>(null)
const latestBatch = ref<BookingEvent[]>([])

async function runBatch() {
  if (!jsonlText.value.trim()) return
  submitting.value = true
  error.value = null
  try {
    const results = await api.processJsonlEvents(jsonlText.value)
    latestBatch.value = results
    emit('processed', results)
  } catch (err) {
    error.value = err instanceof Error ? err.message : 'Failed to process events.'
  } finally {
    submitting.value = false
  }
}

function outcomeStyle(outcome: BookingEvent['outcome']) {
  if (outcome === 'applied') return 'pill-status-ready'
  if (outcome === 'duplicate') return 'pill-status-occupied'
  return 'pill-skip'
}
</script>

<template>
  <div
    v-if="open"
    class="backdrop modal-mode"
    role="dialog"
    aria-modal="true"
    @click.self="$emit('close')"
  >
    <div class="sheet">
      <div class="sheet-header">
        <div>
          <h2 class="sheet-title">PMS Booking Updates</h2>
          <p class="sheet-subtitle">
            Idempotent by <code>event_id</code> and ordered by <code>occurred_at</code> so duplicate or late events stay safe.
          </p>
        </div>
        <button type="button" class="btn btn-ghost btn-sm" @click="$emit('close')">
          Close
        </button>
      </div>

      <div style="margin-bottom: 10px">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px">
          <label class="section-label" style="margin: 0" for="events-jsonl-input">
            Events JSONL
          </label>
          <button
            type="button"
            class="btn btn-ghost btn-sm"
            @click="jsonlText = SAMPLE_JSONL"
          >
            Load sample
          </button>
        </div>
        <textarea
          id="events-jsonl-input"
          v-model="jsonlText"
          class="field"
          style="font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; min-height: 120px"
        />
      </div>

      <div v-if="error" class="error-banner" style="margin-bottom: 10px">
        <span>{{ error }}</span>
      </div>

      <button
        type="button"
        class="btn btn-primary btn-lg"
        :disabled="submitting || !jsonlText.trim()"
        @click="runBatch"
      >
        {{ submitting ? 'Processing…' : 'Process Booking Events' }}
      </button>

      <div v-if="latestBatch.length > 0" class="section">
        <span class="section-label">Batch Results</span>
        <div style="display: flex; flex-direction: column; gap: 6px">
          <div
            v-for="(ev, idx) in latestBatch"
            :key="`${ev.event_id}-${idx}`"
            class="task-row"
            style="align-items: center; justify-content: space-between"
          >
            <div style="font-size: 12.5px">
              <strong>{{ ev.event_id }}</strong> · Room {{ ev.room_number }} {{ ev.event_type }}
              <div style="color: var(--text-muted); font-size: 11.5px">{{ ev.note }}</div>
            </div>
            <span class="pill" :class="outcomeStyle(ev.outcome)">
              {{ ev.outcome }}
            </span>
          </div>
        </div>
      </div>

      <div v-else-if="recentEvents.length > 0" class="section">
        <span class="section-label">Recent Event Log</span>
        <div style="display: flex; flex-direction: column; gap: 6px">
          <div
            v-for="ev in recentEvents.slice(0, 6)"
            :key="ev.event_id"
            class="task-row"
            style="align-items: center; justify-content: space-between"
          >
            <div style="font-size: 12.5px">
              <strong>{{ ev.event_id }}</strong> · Room {{ ev.room_number }} {{ ev.event_type }}
            </div>
            <span class="pill" :class="outcomeStyle(ev.outcome)">
              {{ ev.outcome }}
            </span>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
