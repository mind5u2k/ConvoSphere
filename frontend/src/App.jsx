import { useCallback, useEffect, useRef, useState } from 'react'
import { api, AuthError, tokens } from './api'
import { ChatSocket } from './ws'
import AuthScreen from './components/AuthScreen'
import Sidebar from './components/Sidebar'
import ChatWindow from './components/ChatWindow'
import NewConversationModal from './components/NewConversationModal'
import { uuid } from './utils'

export default function App() {
  const [user, setUser] = useState(() => tokens.user)
  const [conversations, setConversations] = useState([])
  const [activeId, setActiveId] = useState(null)
  const [messagesByConv, setMessagesByConv] = useState({})
  const [pageState, setPageState] = useState({})
  const [presence, setPresence] = useState({})
  const [typingUsers, setTypingUsers] = useState({})
  const [connectionStatus, setConnectionStatus] = useState('offline')
  const [showNewModal, setShowNewModal] = useState(false)
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState('')

  const socketRef = useRef(null)
  const activeIdRef = useRef(null)
  const typingTimers = useRef({})

  activeIdRef.current = activeId

  const logout = useCallback(() => {
    socketRef.current?.close()
    socketRef.current = null
    tokens.clear()
    setUser(null)
    setConversations([])
    setMessagesByConv({})
    setActiveId(null)
    setPresence({})
    setConnectionStatus('offline')
  }, [])

  // ------------------------------------------------------------ data load

  const refreshConversations = useCallback(async () => {
    try {
      const result = await api.listConversations()
      setConversations(result)
      return result
    } catch (err) {
      if (err instanceof AuthError) logout()
      else setError(err.message)
      return []
    }
  }, [logout])

  useEffect(() => {
    if (!user) return
    refreshConversations()
  }, [user, refreshConversations])

  // ---------------------------------------------------------- socket wire

  const handleEvent = useCallback(
    (event) => {
      if (event.type === 'message.new') {
        const message = event.message
        setMessagesByConv((prev) => {
          const existing = prev[message.conversation_id] || []
          // Replace the optimistic copy if this is our own echo.
          const withoutOptimistic = existing.filter(
            (m) => !(m.pending && m.client_id && m.client_id === message.client_id),
          )
          if (withoutOptimistic.some((m) => m.id === message.id)) return prev
          return {
            ...prev,
            [message.conversation_id]: [...withoutOptimistic, message],
          }
        })

        setConversations((prev) => {
          const isActive = message.conversation_id === activeIdRef.current
          const updated = prev.map((c) =>
            c.id === message.conversation_id
              ? {
                  ...c,
                  last_message: message,
                  last_message_at: message.created_at,
                  unread_count:
                    isActive || message.sender_id === user?.id
                      ? 0
                      : (c.unread_count || 0) + 1,
                }
              : c,
          )
          // A conversation created by someone else won't be in the list yet.
          if (!updated.some((c) => c.id === message.conversation_id)) {
            refreshConversations()
          }
          return [...updated].sort(
            (a, b) => new Date(b.last_message_at) - new Date(a.last_message_at),
          )
        })

        if (message.conversation_id === activeIdRef.current) {
          socketRef.current?.markRead(message.conversation_id)
        }
        return
      }

      if (event.type === 'msg.ack') {
        // Reconcile the optimistic bubble even if the fan-out echo is delayed.
        const message = event.message
        if (!message) return
        setMessagesByConv((prev) => {
          const existing = prev[message.conversation_id] || []
          const replaced = existing.map((m) =>
            m.pending && m.client_id === event.client_id ? message : m,
          )
          return { ...prev, [message.conversation_id]: replaced }
        })
        return
      }

      if (event.type === 'presence') {
        setPresence((prev) => ({ ...prev, [event.user_id]: event.status }))
        return
      }

      if (event.type === 'typing') {
        const key = `${event.conversation_id}:${event.user_id}`
        clearTimeout(typingTimers.current[key])
        if (event.is_typing) {
          setTypingUsers((prev) => ({ ...prev, [key]: event.display_name }))
          typingTimers.current[key] = setTimeout(() => {
            setTypingUsers((prev) => {
              const next = { ...prev }
              delete next[key]
              return next
            })
          }, 4000)
        } else {
          setTypingUsers((prev) => {
            const next = { ...prev }
            delete next[key]
            return next
          })
        }
      }
    },
    [user, refreshConversations],
  )

  useEffect(() => {
    if (!user || !tokens.access) return
    const socket = new ChatSocket({
      token: tokens.access,
      onEvent: handleEvent,
      onStatus: setConnectionStatus,
    })
    socketRef.current = socket
    socket.connect()
    return () => {
      socket.close()
      socketRef.current = null
    }
    // Reconnect only on identity change — handleEvent is kept fresh via refs
    // inside the callback itself.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.id])

  // Keep the socket's handler pointing at the latest closure.
  useEffect(() => {
    if (socketRef.current) socketRef.current.onEvent = handleEvent
  }, [handleEvent])

  // ------------------------------------------------------------- messages

  const openConversation = useCallback(
    async (conversationId) => {
      setActiveId(conversationId)
      setConversations((prev) =>
        prev.map((c) => (c.id === conversationId ? { ...c, unread_count: 0 } : c)),
      )

      if (!messagesByConv[conversationId]) {
        try {
          const page = await api.listMessages(conversationId)
          setMessagesByConv((prev) => ({ ...prev, [conversationId]: page.messages }))
          setPageState((prev) => ({
            ...prev,
            [conversationId]: { cursor: page.next_cursor, hasMore: page.has_more },
          }))
        } catch (err) {
          if (err instanceof AuthError) logout()
          else setError(err.message)
          return
        }
      }

      socketRef.current?.markRead(conversationId)
      api.markRead(conversationId).catch(() => {})
    },
    [messagesByConv, logout],
  )

  async function loadMore() {
    const state = pageState[activeId]
    if (!state?.cursor || loadingMore) return
    setLoadingMore(true)
    try {
      const page = await api.listMessages(activeId, { cursor: state.cursor })
      setMessagesByConv((prev) => ({
        ...prev,
        [activeId]: [...page.messages, ...(prev[activeId] || [])],
      }))
      setPageState((prev) => ({
        ...prev,
        [activeId]: { cursor: page.next_cursor, hasMore: page.has_more },
      }))
    } catch (err) {
      setError(err.message)
    } finally {
      setLoadingMore(false)
    }
  }

  function sendMessage(content) {
    const clientId = uuid()
    const optimistic = {
      id: `pending-${clientId}`,
      client_id: clientId,
      conversation_id: activeId,
      sender_id: user.id,
      content,
      type: 'text',
      created_at: new Date().toISOString(),
      pending: true,
    }
    setMessagesByConv((prev) => ({
      ...prev,
      [activeId]: [...(prev[activeId] || []), optimistic],
    }))

    const sent = socketRef.current?.sendMessage({
      conversationId: activeId,
      content,
      clientId,
    })

    // Socket down: fall back to the REST endpoint so the message still lands.
    if (!sent) {
      api
        .sendMessage({ conversation_id: activeId, content, client_id: clientId })
        .catch((err) => setError(err.message))
    }
  }

  function handleTyping(isTyping) {
    if (activeId) socketRef.current?.sendTyping(activeId, isTyping)
  }

  async function handleCreated(conversation) {
    setShowNewModal(false)
    await refreshConversations()
    openConversation(conversation.id)
  }

  // ----------------------------------------------------------------- view

  if (!user) {
    return (
      <AuthScreen
        onAuthenticated={(result) => {
          tokens.save(result)
          setUser(result.user)
        }}
      />
    )
  }

  const activeConversation = conversations.find((c) => c.id === activeId)
  const activeTyping = Object.fromEntries(
    Object.entries(typingUsers).filter(([key]) => key.startsWith(`${activeId}:`)),
  )

  return (
    <div className={`app ${activeId ? 'has-active' : ''}`}>
      <Sidebar
        user={user}
        conversations={conversations}
        activeId={activeId}
        presence={presence}
        connectionStatus={connectionStatus}
        onSelect={openConversation}
        onNewConversation={() => setShowNewModal(true)}
        onLogout={logout}
      />

      {activeConversation ? (
        <ChatWindow
          conversation={activeConversation}
          currentUser={user}
          messages={messagesByConv[activeId] || []}
          presence={presence}
          typingUsers={activeTyping}
          hasMore={Boolean(pageState[activeId]?.hasMore)}
          loadingMore={loadingMore}
          onLoadMore={loadMore}
          onSend={sendMessage}
          onTyping={handleTyping}
        />
      ) : (
        <div className="chat-placeholder">
          <div>
            <h2>Welcome, {user.display_name}</h2>
            <p>Pick a conversation on the left, or start a new one.</p>
          </div>
        </div>
      )}

      {showNewModal && (
        <NewConversationModal
          onClose={() => setShowNewModal(false)}
          onCreated={handleCreated}
        />
      )}

      {error && (
        <div
          className="error-banner"
          style={{ position: 'fixed', bottom: 20, right: 20, zIndex: 100 }}
          onClick={() => setError('')}
          role="alert"
        >
          {error} — click to dismiss
        </div>
      )}
    </div>
  )
}
