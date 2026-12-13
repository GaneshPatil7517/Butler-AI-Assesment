export type RoomStatus = 'occupied' | 'dirty' | 'ready'
export type TaskKind = 'cleaning' | 'request' | 'note'
export type TaskStatus = 'open' | 'done'

export interface Task {
  id: number
  room_number: string
  kind: TaskKind
  title: string
  detail: string
  status: TaskStatus
  source: string
  created_at: string
  completed_at: string | null
}

export interface Room {
  room_number: string
  floor: number
  room_type: string
  status: RoomStatus
  guest_name: string | null
  assigned_cleaner: string | null
  arriving_today: boolean
  skip_cleaning_today: boolean
  last_booking_event_at: string | null
  updated_at: string
  tasks: Task[]
}

export interface GuestRequest {
  id: number
  raw_message: string
  room_number: string | null
  status: 'applied' | 'needs_review' | 'dismissed'
  confidence: string | null
  review_reason: string | null
  parsed_summary: string | null
  ai_payload: {
    room_number?: string | null
    skip_cleaning_today?: boolean
    actions?: Array<{ kind: TaskKind; title: string; detail: string }>
    summary?: string
  } | null
  created_at: string
  resolved_at: string | null
}

export interface BookingEvent {
  event_id: string
  event_type: 'checkout' | 'checkin'
  room_number: string
  occurred_at: string
  received_at: string
  outcome: 'applied' | 'duplicate' | 'stale_ignored'
  note: string | null
}

export interface BoardData {
  rooms: Room[]
  cleaners: string[]
  review_queue: GuestRequest[]
  recent_events: BookingEvent[]
}
