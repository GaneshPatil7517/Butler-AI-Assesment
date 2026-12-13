import type {
  BoardData,
  BookingEvent,
  GuestRequest,
  Room,
  TaskKind,
  TaskStatus,
} from './types'

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: {
      'Content-Type': 'application/json',
      ...(options?.headers ?? {}),
    },
    ...options,
  })

  if (!res.ok) {
    let detail = `Request failed (${res.status})`
    try {
      const data = await res.json()
      if (typeof data?.detail === 'string') {
        detail = data.detail
      }
    } catch {
      // ignore non-JSON errors
    }
    throw new Error(detail)
  }

  return res.json() as Promise<T>
}

export const api = {
  getBoard(): Promise<BoardData> {
    return request<BoardData>('/api/board')
  },

  assignCleaner(roomNumber: string, cleaner: string | null): Promise<Room> {
    return request<Room>(`/api/rooms/${encodeURIComponent(roomNumber)}/cleaner`, {
      method: 'PATCH',
      body: JSON.stringify({ cleaner }),
    })
  },

  checkoutRoom(roomNumber: string): Promise<Room> {
    return request<Room>(`/api/rooms/${encodeURIComponent(roomNumber)}/checkout`, {
      method: 'POST',
    })
  },

  markRoomCleaned(roomNumber: string): Promise<Room> {
    return request<Room>(`/api/rooms/${encodeURIComponent(roomNumber)}/cleaned`, {
      method: 'POST',
    })
  },

  checkinRoom(roomNumber: string, guestName?: string): Promise<Room> {
    return request<Room>(`/api/rooms/${encodeURIComponent(roomNumber)}/checkin`, {
      method: 'POST',
      body: JSON.stringify({ guest_name: guestName || null }),
    })
  },

  createTask(
    roomNumber: string,
    payload: { kind: TaskKind; title: string; detail?: string },
  ): Promise<Room> {
    return request<Room>(`/api/rooms/${encodeURIComponent(roomNumber)}/tasks`, {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  updateTaskStatus(taskId: number, status: TaskStatus): Promise<Room> {
    return request<Room>(`/api/tasks/${taskId}`, {
      method: 'PATCH',
      body: JSON.stringify({ status }),
    })
  },

  submitGuestRequest(payload: {
    message: string
    room_number?: string | null
  }): Promise<GuestRequest> {
    return request<GuestRequest>('/api/guest-requests', {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  resolveGuestRequest(
    requestId: number,
    payload: {
      action: 'apply' | 'dismiss'
      room_number?: string | null
      kind?: TaskKind
      title?: string
      detail?: string
      skip_cleaning_today?: boolean
    },
  ): Promise<GuestRequest> {
    return request<GuestRequest>(`/api/guest-requests/${requestId}/resolve`, {
      method: 'POST',
      body: JSON.stringify(payload),
    })
  },

  processJsonlEvents(jsonl: string): Promise<BookingEvent[]> {
    return request<BookingEvent[]>('/api/events/jsonl', {
      method: 'POST',
      body: JSON.stringify({ jsonl }),
    })
  },

  resetDemo(): Promise<BoardData> {
    return request<BoardData>('/api/demo/reset', {
      method: 'POST',
    })
  },
}
