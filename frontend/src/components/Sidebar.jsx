import { conversationTitle, initials, otherMember } from '../utils'

export default function Sidebar({
  user,
  conversations,
  activeId,
  presence,
  connectionStatus,
  onSelect,
  onNewConversation,
  onLogout,
}) {
  const statusLabel = {
    online: 'Connected',
    connecting: 'Connecting…',
    reconnecting: 'Reconnecting…',
    offline: 'Offline',
  }[connectionStatus] || 'Offline'

  return (
    <aside className="sidebar">
      <div className="sidebar-header">
        <div className="brand-row">
          <span className="brand">ConvoSphere</span>
          <span
            className={`status-dot ${connectionStatus}`}
            title={statusLabel}
            aria-label={statusLabel}
          />
        </div>
        <button
          className="icon-btn"
          onClick={onNewConversation}
          title="New conversation"
          aria-label="New conversation"
        >
          +
        </button>
      </div>

      <div className="sidebar-user">
        <span className="avatar sm">{initials(user.display_name)}</span>
        <span className="name">{user.display_name}</span>
        <button className="link-btn" onClick={onLogout}>
          Sign out
        </button>
      </div>

      <div className="conversation-list">
        {conversations.length === 0 && (
          <p className="empty-hint">
            No conversations yet.
            <br />
            Tap + to start one.
          </p>
        )}

        {conversations.map((conversation) => {
          const other = otherMember(conversation, user.id)
          const isOnline = other && presence[other.id] === 'online'
          const title = conversationTitle(conversation, user.id)
          const preview = conversation.last_message?.content || 'No messages yet'

          return (
            <button
              key={conversation.id}
              className={`conversation-item ${conversation.id === activeId ? 'active' : ''}`}
              onClick={() => onSelect(conversation.id)}
            >
              <span className="avatar">
                {initials(title)}
                {conversation.type === 'direct' && (
                  <span className={`presence ${isOnline ? 'online' : ''}`} />
                )}
              </span>
              <span className="conversation-meta">
                <span className="conversation-title">{title}</span>
                <span className="conversation-preview">{preview}</span>
              </span>
              {conversation.unread_count > 0 && (
                <span className="unread-badge">
                  {conversation.unread_count > 99 ? '99+' : conversation.unread_count}
                </span>
              )}
            </button>
          )
        })}
      </div>
    </aside>
  )
}
