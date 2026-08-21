import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import {
  conversationTitle,
  dayKey,
  formatDay,
  formatTime,
  initials,
  otherMember,
} from '../utils'

export default function ChatWindow({
  conversation,
  currentUser,
  messages,
  presence,
  typingUsers,
  hasMore,
  loadingMore,
  onLoadMore,
  onSend,
  onTyping,
}) {
  const [draft, setDraft] = useState('')
  const listRef = useRef(null)
  const textareaRef = useRef(null)
  const typingTimeout = useRef(null)
  const pinnedToBottom = useRef(true)

  const other = otherMember(conversation, currentUser.id)
  const isOnline = other && presence[other.id] === 'online'
  const title = conversationTitle(conversation, currentUser.id)

  const subtitle =
    conversation.type === 'group'
      ? `${conversation.members.length} members`
      : isOnline
        ? 'Online'
        : 'Offline'

  // Track whether the user is reading history; if so, don't yank them to the bottom.
  function handleScroll() {
    const el = listRef.current
    if (!el) return
    const distance = el.scrollHeight - el.scrollTop - el.clientHeight
    pinnedToBottom.current = distance < 120
  }

  useLayoutEffect(() => {
    const el = listRef.current
    if (el && pinnedToBottom.current) el.scrollTop = el.scrollHeight
  }, [messages])

  useEffect(() => {
    pinnedToBottom.current = true
    const el = listRef.current
    if (el) el.scrollTop = el.scrollHeight
    setDraft('')
  }, [conversation.id])

  function handleDraftChange(event) {
    setDraft(event.target.value)
    onTyping(true)
    clearTimeout(typingTimeout.current)
    typingTimeout.current = setTimeout(() => onTyping(false), 2000)
  }

  function submit() {
    const content = draft.trim()
    if (!content) return
    onSend(content)
    setDraft('')
    clearTimeout(typingTimeout.current)
    onTyping(false)
    pinnedToBottom.current = true
    textareaRef.current?.focus()
  }

  function handleKeyDown(event) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      submit()
    }
  }

  const typingNames = Object.values(typingUsers)
  const typingLine =
    typingNames.length === 1
      ? `${typingNames[0]} is typing…`
      : typingNames.length > 1
        ? `${typingNames.length} people are typing…`
        : ''

  let lastDay = null
  let lastSender = null

  return (
    <section className="chat">
      <header className="chat-header">
        <span className="avatar">
          {initials(title)}
          {conversation.type === 'direct' && (
            <span className={`presence ${isOnline ? 'online' : ''}`} />
          )}
        </span>
        <div>
          <div className="chat-title">{title}</div>
          <div className="chat-subtitle">{subtitle}</div>
        </div>
      </header>

      <div className="message-list" ref={listRef} onScroll={handleScroll}>
        {hasMore && (
          <button className="load-more" onClick={onLoadMore} disabled={loadingMore}>
            {loadingMore ? 'Loading…' : 'Load earlier messages'}
          </button>
        )}

        {messages.length === 0 && (
          <p className="empty-hint">No messages yet — say hello.</p>
        )}

        {messages.map((message) => {
          const own = message.sender_id === currentUser.id
          const day = dayKey(message.created_at)
          const showDay = day !== lastDay
          const grouped = !showDay && lastSender === message.sender_id
          lastDay = day
          lastSender = message.sender_id

          const sender = conversation.members.find(
            (m) => m.user.id === message.sender_id,
          )?.user

          return (
            <div key={message.id} style={{ display: 'contents' }}>
              {showDay && <div className="day-divider">{formatDay(message.created_at)}</div>}
              <div className={`message-row ${own ? 'own' : ''} ${grouped ? 'grouped' : ''}`}>
                <div className={`bubble ${message.pending ? 'pending' : ''}`}>
                  {conversation.type === 'group' && !own && !grouped && (
                    <div className="bubble-sender">
                      {sender?.display_name || 'Unknown'}
                    </div>
                  )}
                  {message.content}
                  <span className="bubble-time">
                    {message.pending ? 'sending…' : formatTime(message.created_at)}
                  </span>
                </div>
              </div>
            </div>
          )
        })}
      </div>

      <div className="typing-line">{typingLine}</div>

      <div className="composer">
        <textarea
          ref={textareaRef}
          rows={1}
          value={draft}
          onChange={handleDraftChange}
          onKeyDown={handleKeyDown}
          placeholder={`Message ${title}…`}
          aria-label="Message"
        />
        <button className="send-btn" onClick={submit} disabled={!draft.trim()}>
          Send
        </button>
      </div>
    </section>
  )
}
