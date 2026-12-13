<script setup lang="ts">
import { computed } from 'vue'
import type { Room } from '../types'

const props = defineProps<{
  room: Room
}>()

defineEmits<{
  select: [room: Room]
}>()

const openTasks = computed(() =>
  props.room.tasks.filter((t) => t.status === 'open'),
)
</script>

<template>
  <button type="button" class="room-card" @click="$emit('select', room)">
    <div class="room-card-top">
      <div class="room-number-row">
        <span class="room-number">{{ room.room_number }}</span>
        <span class="room-type">{{ room.room_type }}</span>
      </div>

      <div class="room-badges">
        <span v-if="room.arriving_today" class="pill pill-priority">
          Arriving today
        </span>
        <span v-if="room.skip_cleaning_today" class="pill pill-skip">
          Skip clean
        </span>
      </div>
    </div>

    <div class="room-card-meta">
      <span>
        {{ room.guest_name ? room.guest_name : room.status === 'dirty' ? 'Awaiting turnover' : 'Vacant' }}
      </span>
      <span
        class="cleaner-tag"
        :class="{ unassigned: !room.assigned_cleaner }"
      >
        {{ room.assigned_cleaner ? room.assigned_cleaner : 'Unassigned' }}
      </span>
    </div>

    <div v-if="openTasks.length > 0" class="task-preview">
      <div
        v-for="task in openTasks.slice(0, 2)"
        :key="task.id"
        class="task-preview-item"
      >
        <span>•</span>
        <span>{{ task.title }}</span>
      </div>
      <div v-if="openTasks.length > 2" class="task-preview-more">
        +{{ openTasks.length - 2 }} more
      </div>
    </div>
  </button>
</template>
