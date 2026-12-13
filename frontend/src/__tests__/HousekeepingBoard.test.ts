import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../App.vue'
import { api } from '../api'
import RoomSheet from '../components/RoomSheet.vue'
import type { BoardData, Room } from '../types'

const sampleRooms: Room[] = [
  {
    room_number: '101',
    floor: 1,
    room_type: 'Deluxe King',
    status: 'occupied',
    guest_name: 'Aarav Mehta',
    assigned_cleaner: null,
    arriving_today: false,
    skip_cleaning_today: false,
    last_booking_event_at: null,
    updated_at: '2026-12-13T10:00:00Z',
    tasks: [],
  },
  {
    room_number: '103',
    floor: 1,
    room_type: 'Deluxe King',
    status: 'dirty',
    guest_name: null,
    assigned_cleaner: 'Maria',
    arriving_today: true,
    skip_cleaning_today: false,
    last_booking_event_at: null,
    updated_at: '2026-12-13T10:00:00Z',
    tasks: [
      {
        id: 1,
        room_number: '103',
        kind: 'cleaning',
        title: 'Turnover cleaning',
        detail: 'Prepare for arrival.',
        status: 'open',
        source: 'system',
        created_at: '2026-12-13T10:00:00Z',
        completed_at: null,
      },
    ],
  },
  {
    room_number: '105',
    floor: 1,
    room_type: 'Standard Queen',
    status: 'dirty',
    guest_name: null,
    assigned_cleaner: 'Elena',
    arriving_today: false,
    skip_cleaning_today: false,
    last_booking_event_at: null,
    updated_at: '2026-12-13T10:00:00Z',
    tasks: [],
  },
  {
    room_number: '102',
    floor: 1,
    room_type: 'Standard Queen',
    status: 'ready',
    guest_name: null,
    assigned_cleaner: null,
    arriving_today: true,
    skip_cleaning_today: false,
    last_booking_event_at: null,
    updated_at: '2026-12-13T10:00:00Z',
    tasks: [],
  },
]

const sampleBoard: BoardData = {
  rooms: sampleRooms,
  cleaners: ['Maria', 'Elena', 'Priya', 'Carlos'],
  review_queue: [],
  recent_events: [],
}

describe('Housekeeping Board', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('groups rooms by status and supports 1-tap cleaner filtering', async () => {
    vi.spyOn(api, 'getBoard').mockResolvedValue(sampleBoard)

    const wrapper = mount(App)
    await flushPromises()

    expect(wrapper.text()).toContain('Occupied')
    expect(wrapper.text()).toContain('Dirty')
    expect(wrapper.text()).toContain('Ready')
    expect(wrapper.findAll('.room-card')).toHaveLength(4)

    // Filter to Maria's rooms only
    const mariaBtn = wrapper
      .findAll('.cleaner-filter-bar button')
      .find((b) => b.text().includes('Maria'))
    expect(mariaBtn).toBeDefined()
    await mariaBtn!.trigger('click')

    const visibleCards = wrapper.findAll('.room-card')
    expect(visibleCards).toHaveLength(1)
    expect(visibleCards[0].text()).toContain('103')
  })

  it('shows error banner with retry when board fails to load', async () => {
    vi.spyOn(api, 'getBoard').mockRejectedValueOnce(new Error('Network offline'))

    const wrapper = mount(App)
    await flushPromises()

    expect(wrapper.find('.error-banner').text()).toContain('Network offline')
  })
})

describe('RoomSheet', () => {
  it('emits checkout, assignCleaner, and toggleTask events on tap', async () => {
    const occupiedRoom = sampleRooms[0]
    const wrapper = mount(RoomSheet, {
      props: {
        room: occupiedRoom,
        cleaners: ['Maria', 'Elena'],
        busy: false,
      },
    })

    const checkoutBtn = wrapper
      .findAll('button')
      .find((b) => b.text().includes('Check Guest Out'))
    await checkoutBtn!.trigger('click')
    expect(wrapper.emitted('checkout')).toEqual([['101']])

    const mariaChip = wrapper
      .findAll('.chip')
      .find((b) => b.text().trim() === 'Maria')
    await mariaChip!.trigger('click')
    expect(wrapper.emitted('assignCleaner')).toEqual([['101', 'Maria']])

    await wrapper.setProps({ room: sampleRooms[1] })
    const checkbox = wrapper.find('input.task-check')
    await checkbox.setValue(true)
    expect(wrapper.emitted('toggleTask')?.[0]?.[0]).toMatchObject({ id: 1 })
  })
})
