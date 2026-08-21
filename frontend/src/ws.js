/**
 * WebSocket client with heartbeats, exponential-backoff reconnect and an
 * outbound queue so messages typed during a blip are not lost.
 */

const HEARTBEAT_MS = 25_000
const MAX_BACKOFF_MS = 30_000

export class ChatSocket {
  constructor({ token, onEvent, onStatus }) {
    this.token = token
    this.onEvent = onEvent || (() => {})
    this.onStatus = onStatus || (() => {})
    this.socket = null
    this.heartbeat = null
    this.reconnectTimer = null
    this.attempt = 0
    this.closedByUs = false
    this.queue = []
  }

  get url() {
    const configured = import.meta.env.VITE_WS_URL
    if (configured) return `${configured}?token=${encodeURIComponent(this.token)}`
    const scheme = window.location.protocol === 'https:' ? 'wss' : 'ws'
    return `${scheme}://${window.location.host}/ws/connect?token=${encodeURIComponent(
      this.token,
    )}`
  }

  connect() {
    this.closedByUs = false
    this.onStatus(this.attempt === 0 ? 'connecting' : 'reconnecting')

    let socket
    try {
      socket = new WebSocket(this.url)
    } catch {
      this.scheduleReconnect()
      return
    }
    this.socket = socket

    socket.onopen = () => {
      this.attempt = 0
      this.onStatus('online')
      this.startHeartbeat()
      // Flush anything queued while we were down.
      const pending = this.queue.splice(0)
      pending.forEach((frame) => this.send(frame))
    }

    socket.onmessage = (event) => {
      let payload
      try {
        payload = JSON.parse(event.data)
      } catch {
        return
      }
      if (payload.type === 'pong') return
      this.onEvent(payload)
    }

    socket.onclose = () => {
      this.stopHeartbeat()
      if (this.closedByUs) {
        this.onStatus('offline')
        return
      }
      this.scheduleReconnect()
    }

    socket.onerror = () => {
      // onclose always follows; reconnect is handled there.
    }
  }

  scheduleReconnect() {
    this.onStatus('reconnecting')
    // 1s, 2s, 4s, 8s … capped, with jitter to avoid a thundering herd.
    const base = Math.min(1000 * 2 ** this.attempt, MAX_BACKOFF_MS)
    const delay = base + Math.random() * 500
    this.attempt += 1
    clearTimeout(this.reconnectTimer)
    this.reconnectTimer = setTimeout(() => this.connect(), delay)
  }

  startHeartbeat() {
    this.stopHeartbeat()
    this.heartbeat = setInterval(() => {
      this.send({ type: 'ping' })
    }, HEARTBEAT_MS)
  }

  stopHeartbeat() {
    if (this.heartbeat) clearInterval(this.heartbeat)
    this.heartbeat = null
  }

  send(frame) {
    if (this.socket && this.socket.readyState === WebSocket.OPEN) {
      this.socket.send(JSON.stringify(frame))
      return true
    }
    // Heartbeats are worthless once queued; everything else waits for reconnect.
    if (frame.type !== 'ping') this.queue.push(frame)
    return false
  }

  sendMessage({ conversationId, content, clientId }) {
    return this.send({
      type: 'msg.send',
      conversation_id: conversationId,
      content,
      client_id: clientId,
    })
  }

  sendTyping(conversationId, isTyping) {
    this.send({ type: 'typing', conversation_id: conversationId, is_typing: isTyping })
  }

  markRead(conversationId) {
    this.send({ type: 'read', conversation_id: conversationId })
  }

  close() {
    this.closedByUs = true
    this.stopHeartbeat()
    clearTimeout(this.reconnectTimer)
    if (this.socket) this.socket.close()
    this.socket = null
  }
}
