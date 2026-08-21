/** Small formatting/derivation helpers shared by the components. */

export function initials(name = '') {
  const parts = name.trim().split(/\s+/).filter(Boolean)
  if (!parts.length) return '?'
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase()
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase()
}

export function conversationTitle(conversation, currentUserId) {
  if (!conversation) return ''
  if (conversation.type === 'group') return conversation.name || 'Group'
  const other = (conversation.members || []).find((m) => m.user.id !== currentUserId)
  return other ? other.user.display_name : 'Direct message'
}

export function otherMember(conversation, currentUserId) {
  if (!conversation || conversation.type === 'group') return null
  const found = (conversation.members || []).find((m) => m.user.id !== currentUserId)
  return found ? found.user : null
}

export function formatTime(iso) {
  if (!iso) return ''
  return new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

export function formatDay(iso) {
  if (!iso) return ''
  const date = new Date(iso)
  const today = new Date()
  const yesterday = new Date()
  yesterday.setDate(today.getDate() - 1)

  const sameDay = (a, b) => a.toDateString() === b.toDateString()
  if (sameDay(date, today)) return 'Today'
  if (sameDay(date, yesterday)) return 'Yesterday'
  return date.toLocaleDateString([], { month: 'short', day: 'numeric', year: 'numeric' })
}

export function dayKey(iso) {
  return iso ? new Date(iso).toDateString() : ''
}

/** RFC4122-ish id; crypto.randomUUID is unavailable on insecure origins. */
export function uuid() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID()
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0
    const v = c === 'x' ? r : (r & 0x3) | 0x8
    return v.toString(16)
  })
}
