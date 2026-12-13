<script setup lang="ts">
import { reactive, watch } from 'vue'
import { api } from '../api'
import type { GuestRequest, Room, TaskKind } from '../types'

const props = defineProps<{
  open: boolean
  items: GuestRequest[]
  rooms: Room[]
}>()

const emit = defineEmits<{
  close: []
  resolved: [message: string]
}>()

interface Draft {
  room_number: string
  kind: TaskKind
  title: string
  skip_cleaning_today: boolean
  busy: boolean
  error: string | null
}

const drafts = reactive<Record<number, Draft>>({})

watch(
  () => props.items,
  (list) => {
    for (const item of list) {
      if (!drafts[item.id]) {
        const firstAction = item.ai_payload?.actions?.[0]
        drafts[item.id] = {
          room_number: item.room_number ?? item.ai_payload?.room_number ?? '',
          kind: firstAction?.kind ?? 'request',
          title: firstAction?.title ?? item.raw_message.slice(0, 90),
          skip_cleaning_today: Boolean(item.ai_payload?.skip_cleaning_today),
          busy: false,
          error: null,
        }
      }
    }
  },
  { immediate: true },
)

async function applyItem(item: GuestRequest) {
  const draft = drafts[item.id]
  if (!draft) return
  draft.busy = true
  draft.error = null
  try {
    await api.resolveGuestRequest(item.id, {
      action: 'apply',
      room_number: draft.room_number || null,
      kind: draft.kind,
      title: draft.title.trim(),
      detail: item.raw_message,
      skip_cleaning_today: draft.skip_cleaning_today,
    })
    delete drafts[item.id]
    emit('resolved', `Added request to Room ${draft.room_number}`)
  } catch (err) {
    draft.error = err instanceof Error ? err.message : 'Could not apply request.'
  } finally {
    draft.busy = false
  }
}

async function dismissItem(item: GuestRequest) {
  const draft = drafts[item.id]
  if (!draft) return
  draft.busy = true
  draft.error = null
  try {
    await api.resolveGuestRequest(item.id, { action: 'dismiss' })
    delete drafts[item.id]
    emit('resolved', 'Dismissed request from review queue')
  } catch (err) {
    draft.error = err instanceof Error ? err.message : 'Could not dismiss request.'
  } finally {
    draft.busy = false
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
          <h2 class="sheet-title">Needs Staff Review ({{ items.length }})</h2>
          <p class="sheet-subtitle">
            Unclear or unparsed guest messages are held here so nothing is lost or guessed.
          </p>
        </div>
        <button type="button" class="btn btn-ghost btn-sm" @click="$emit('close')">
          Close
        </button>
      </div>

      <div v-if="items.length === 0" class="empty-column">
        Nothing waiting for review right now.
      </div>

      <div v-else style="display: flex; flex-direction: column; gap: 12px">
        <div v-for="item in items" :key="item.id" class="review-card">
          <div class="quote-box">“{{ item.raw_message }}”</div>
          <div style="font-size: 12.5px; color: var(--review-text)">
            {{ item.review_reason }}
          </div>

          <div v-if="drafts[item.id]" style="display: flex; flex-direction: column; gap: 8px">
            <div style="display: grid; grid-template-columns: 1fr 120px; gap: 8px">
              <select v-model="drafts[item.id].room_number" class="field">
                <option value="">Select room…</option>
                <option
                  v-for="room in rooms"
                  :key="room.room_number"
                  :value="room.room_number"
                >
                  Room {{ room.room_number }} ({{ room.status }})
                </option>
              </select>

              <select v-model="drafts[item.id].kind" class="field">
                <option value="request">Task</option>
                <option value="note">Note</option>
                <option value="cleaning">Cleaning</option>
              </select>
            </div>

            <input
              v-model="drafts[item.id].title"
              class="field"
              type="text"
              placeholder="Task or note title"
              maxlength="140"
            />

            <label style="display: flex; align-items: center; gap: 8px; font-size: 13px">
              <input v-model="drafts[item.id].skip_cleaning_today" type="checkbox" />
              <span>Flag room as "Skip cleaning today"</span>
            </label>

            <div v-if="drafts[item.id].error" style="color: #991b1b; font-size: 12.5px">
              {{ drafts[item.id].error }}
            </div>

            <div style="display: flex; gap: 8px; margin-top: 4px">
              <button
                type="button"
                class="btn btn-primary btn-sm"
                style="flex: 1"
                :disabled="drafts[item.id].busy"
                @click="applyItem(item)"
              >
                Add to Room
              </button>
              <button
                type="button"
                class="btn btn-ghost btn-sm"
                :disabled="drafts[item.id].busy"
                @click="dismissItem(item)"
              >
                Dismiss
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
