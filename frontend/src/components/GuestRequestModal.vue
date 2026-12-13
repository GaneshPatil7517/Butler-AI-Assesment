<script setup lang="ts">
import { ref } from 'vue'
import { api } from '../api'
import type { GuestRequest, Room } from '../types'

defineProps<{
  open: boolean
  rooms: Room[]
}>()

const emit = defineEmits<{
  close: []
  submitted: [result: GuestRequest]
  openRoom: [roomNumber: string]
  openReview: []
}>()

const selectedRoom = ref<string>('')
const message = ref('')
const submitting = ref(false)
const error = ref<string | null>(null)
const lastResult = ref<GuestRequest | null>(null)

const examples = [
  {
    label: 'Towels + skip clean (104)',
    room: '104',
    text: 'Can I have extra towels, and please skip cleaning today.',
  },
  {
    label: 'Auto-detect room (201)',
    room: '',
    text: 'Hi, this is Room 201. Could we get two bottles of water and a baby crib?',
  },
  {
    label: 'Unclear request (review)',
    room: '',
    text: 'Please send someone up right away',
  },
]

function applyExample(ex: { room: string; text: string }) {
  selectedRoom.value = ex.room
  message.value = ex.text
  error.value = null
  lastResult.value = null
}

async function submit() {
  const text = message.value.trim()
  if (!text) return
  submitting.value = true
  error.value = null
  lastResult.value = null

  try {
    const res = await api.submitGuestRequest({
      message: text,
      room_number: selectedRoom.value || null,
    })
    lastResult.value = res
    emit('submitted', res)
    if (res.status === 'applied') {
      message.value = ''
    }
  } catch (err) {
    error.value = err instanceof Error ? err.message : 'Could not submit request.'
  } finally {
    submitting.value = false
  }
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
          <h2 class="sheet-title">Guest Request (AI)</h2>
          <p class="sheet-subtitle">
            Turns a guest message into tasks or notes. Unclear messages go to staff review.
          </p>
        </div>
        <button type="button" class="btn btn-ghost btn-sm" @click="$emit('close')">
          Close
        </button>
      </div>

      <div style="margin-bottom: 12px">
        <span class="section-label">Try an example</span>
        <div class="chip-row">
          <button
            v-for="ex in examples"
            :key="ex.label"
            type="button"
            class="chip"
            @click="applyExample(ex)"
          >
            {{ ex.label }}
          </button>
        </div>
      </div>

      <form @submit.prevent="submit">
        <div style="margin-bottom: 12px">
          <label class="section-label" for="guest-room-select">Room (optional)</label>
          <select id="guest-room-select" v-model="selectedRoom" class="field">
            <option value="">Auto-detect from message</option>
            <option
              v-for="room in rooms"
              :key="room.room_number"
              :value="room.room_number"
            >
              Room {{ room.room_number }} · {{ room.status }}
              {{ room.guest_name ? `(${room.guest_name})` : '' }}
            </option>
          </select>
        </div>

        <div style="margin-bottom: 12px">
          <label class="section-label" for="guest-message-input">Guest Message</label>
          <textarea
            id="guest-message-input"
            v-model="message"
            class="field"
            placeholder="e.g. Can I have extra towels, and please skip cleaning today."
            maxlength="1000"
          />
        </div>

        <div v-if="error" class="error-banner" style="margin-bottom: 12px">
          <span>{{ error }}</span>
        </div>

        <button
          type="submit"
          class="btn btn-primary btn-lg"
          :disabled="submitting || !message.trim()"
        >
          {{ submitting ? 'Analyzing request…' : 'Create Task or Note' }}
        </button>
      </form>

      <div v-if="lastResult" class="result-box" :class="lastResult.status === 'applied' ? 'applied' : 'review'">
        <template v-if="lastResult.status === 'applied'">
          <strong>Added to Room {{ lastResult.room_number }}</strong>
          <div style="margin-top: 4px">{{ lastResult.parsed_summary }}</div>
          <button
            v-if="lastResult.room_number"
            type="button"
            class="btn btn-sm"
            style="margin-top: 10px"
            @click="$emit('openRoom', lastResult.room_number)"
          >
            Open Room {{ lastResult.room_number }}
          </button>
        </template>

        <template v-else>
          <strong>Sent to Staff Review</strong>
          <div style="margin-top: 4px">
            {{ lastResult.review_reason || 'Needs staff confirmation before adding to a room.' }}
          </div>
          <button
            type="button"
            class="btn btn-review btn-sm"
            style="margin-top: 10px"
            @click="$emit('openReview')"
          >
            Review Now
          </button>
        </template>
      </div>
    </div>
  </div>
</template>
