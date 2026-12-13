<script setup lang="ts">
import { ref, watch } from 'vue'
import type { Room, Task, TaskKind } from '../types'

const props = defineProps<{
  room: Room | null
  cleaners: string[]
  busy: boolean
}>()

const emit = defineEmits<{
  close: []
  assignCleaner: [roomNumber: string, cleaner: string | null]
  checkout: [roomNumber: string]
  markCleaned: [roomNumber: string]
  checkin: [roomNumber: string, guestName: string]
  toggleTask: [task: Task]
  addTask: [roomNumber: string, payload: { kind: TaskKind; title: string }]
}>()

const newTaskTitle = ref('')
const newTaskKind = ref<TaskKind>('request')
const guestName = ref('')
const showCheckinForm = ref(false)

watch(
  () => props.room?.room_number,
  () => {
    newTaskTitle.value = ''
    newTaskKind.value = 'request'
    guestName.value = ''
    showCheckinForm.value = false
  },
)

function submitNewTask() {
  if (!props.room) return
  const title = newTaskTitle.value.trim()
  if (!title) return
  emit('addTask', props.room.room_number, { kind: newTaskKind.value, title })
  newTaskTitle.value = ''
}

function submitCheckin() {
  if (!props.room) return
  emit('checkin', props.room.room_number, guestName.value.trim())
  guestName.value = ''
  showCheckinForm.value = false
}

function statusLabel(status: Room['status']): string {
  if (status === 'occupied') return 'Occupied'
  if (status === 'dirty') return 'Dirty'
  return 'Ready'
}
</script>

<template>
  <div
    v-if="room"
    class="backdrop drawer-mode"
    role="dialog"
    aria-modal="true"
    @click.self="$emit('close')"
  >
    <div class="sheet">
      <div class="sheet-header">
        <div>
          <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap">
            <h2 class="sheet-title">Room {{ room.room_number }}</h2>
            <span class="pill" :class="`pill-status-${room.status}`">
              {{ statusLabel(room.status) }}
            </span>
            <span v-if="room.arriving_today" class="pill pill-priority">
              Arriving today
            </span>
            <span v-if="room.skip_cleaning_today" class="pill pill-skip">
              Skip cleaning today
            </span>
          </div>
          <p class="sheet-subtitle">
            Floor {{ room.floor }} · {{ room.room_type }}
            <template v-if="room.guest_name"> · Guest: {{ room.guest_name }}</template>
          </p>
        </div>

        <button type="button" class="btn btn-ghost btn-sm" @click="$emit('close')">
          Close
        </button>
      </div>

      <!-- Primary 1-tap state action -->
      <div>
        <button
          v-if="room.status === 'occupied'"
          type="button"
          class="btn btn-dirty btn-lg"
          :disabled="busy"
          @click="$emit('checkout', room.room_number)"
        >
          {{ busy ? 'Updating…' : 'Check Guest Out' }}
        </button>

        <button
          v-else-if="room.status === 'dirty'"
          type="button"
          class="btn btn-ready btn-lg"
          :disabled="busy"
          @click="$emit('markCleaned', room.room_number)"
        >
          {{ busy ? 'Updating…' : 'Mark Room Cleaned' }}
        </button>

        <div v-else>
          <button
            v-if="!showCheckinForm"
            type="button"
            class="btn btn-primary btn-lg"
            :disabled="busy"
            @click="showCheckinForm = true"
          >
            Check Guest In
          </button>
          <form v-else class="inline-form" style="margin-top: 0" @submit.prevent="submitCheckin">
            <input
              v-model="guestName"
              class="field"
              type="text"
              placeholder="Guest name (optional)"
              maxlength="80"
            />
            <button type="submit" class="btn btn-primary" :disabled="busy">
              Confirm
            </button>
          </form>
        </div>
      </div>

      <!-- Cleaner Assignment -->
      <div class="section">
        <span class="section-label">Assigned Cleaner</span>
        <div class="chip-row">
          <button
            type="button"
            class="chip"
            :class="{ selected: !room.assigned_cleaner }"
            :disabled="busy"
            @click="$emit('assignCleaner', room.room_number, null)"
          >
            Unassigned
          </button>
          <button
            v-for="cleaner in cleaners"
            :key="cleaner"
            type="button"
            class="chip"
            :class="{ selected: room.assigned_cleaner === cleaner }"
            :disabled="busy"
            @click="$emit('assignCleaner', room.room_number, cleaner)"
          >
            {{ cleaner }}
          </button>
        </div>
      </div>

      <!-- Tasks & Notes -->
      <div class="section">
        <span class="section-label">
          Tasks &amp; Notes ({{ room.tasks.filter((t) => t.status === 'open').length }} open)
        </span>

        <div v-if="room.tasks.length === 0" class="empty-column" style="padding: 16px">
          No tasks or notes for this room yet.
        </div>

        <div v-else class="task-list">
          <label
            v-for="task in room.tasks"
            :key="task.id"
            class="task-row"
            :class="{ done: task.status === 'done' }"
          >
            <input
              type="checkbox"
              class="task-check"
              :checked="task.status === 'done'"
              :disabled="busy"
              @change="$emit('toggleTask', task)"
            />
            <div class="task-body">
              <div class="task-title">{{ task.title }}</div>
              <div v-if="task.detail" class="task-detail">{{ task.detail }}</div>
              <div class="task-meta">
                <span>{{ task.kind }}</span>
                <span>·</span>
                <span>via {{ task.source === 'ai' ? 'AI guest parser' : task.source }}</span>
              </div>
            </div>
          </label>
        </div>

        <form class="inline-form" @submit.prevent="submitNewTask">
          <select v-model="newTaskKind" class="field" style="width: 112px; flex-shrink: 0">
            <option value="request">Task</option>
            <option value="note">Note</option>
            <option value="cleaning">Cleaning</option>
          </select>
          <input
            v-model="newTaskTitle"
            class="field"
            type="text"
            placeholder="Add task or note…"
            maxlength="140"
          />
          <button
            type="submit"
            class="btn btn-primary"
            :disabled="busy || !newTaskTitle.trim()"
          >
            Add
          </button>
        </form>
      </div>
    </div>
  </div>
</template>
