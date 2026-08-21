import { useEffect, useState } from 'react'
import { api } from '../api'
import { initials } from '../utils'

export default function NewConversationModal({ onClose, onCreated }) {
  const [mode, setMode] = useState('direct')
  const [users, setUsers] = useState([])
  const [selected, setSelected] = useState([])
  const [groupName, setGroupName] = useState('')
  const [search, setSearch] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let cancelled = false
    const timer = setTimeout(async () => {
      try {
        const result = await api.listUsers(search)
        if (!cancelled) setUsers(result)
      } catch (err) {
        if (!cancelled) setError(err.message)
      }
    }, 200)
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [search])

  function toggle(userId) {
    if (mode === 'direct') {
      setSelected([userId])
      return
    }
    setSelected((prev) =>
      prev.includes(userId) ? prev.filter((id) => id !== userId) : [...prev, userId],
    )
  }

  const canSubmit =
    selected.length > 0 && (mode === 'direct' || groupName.trim().length > 0) && !busy

  async function handleCreate() {
    setError('')
    setBusy(true)
    try {
      const conversation = await api.createConversation({
        type: mode,
        name: mode === 'group' ? groupName.trim() : undefined,
        member_ids: selected,
      })
      onCreated(conversation)
    } catch (err) {
      setError(err.message)
      setBusy(false)
    }
  }

  return (
    <div
      className="modal-backdrop"
      onClick={(event) => event.target === event.currentTarget && onClose()}
      role="dialog"
      aria-modal="true"
    >
      <div className="modal">
        <div className="modal-header">
          <h3>New conversation</h3>
        </div>

        <div className="modal-body">
          <div className="segmented">
            <button
              className={mode === 'direct' ? 'active' : ''}
              onClick={() => {
                setMode('direct')
                setSelected([])
              }}
            >
              Direct
            </button>
            <button
              className={mode === 'group' ? 'active' : ''}
              onClick={() => {
                setMode('group')
                setSelected([])
              }}
            >
              Group
            </button>
          </div>

          {error && <div className="error-banner">{error}</div>}

          {mode === 'group' && (
            <div className="field">
              <label htmlFor="group-name">Group name</label>
              <input
                id="group-name"
                value={groupName}
                onChange={(event) => setGroupName(event.target.value)}
                placeholder="Design Team"
              />
            </div>
          )}

          <input
            className="search-input"
            placeholder="Search people…"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />

          {users.length === 0 ? (
            <p className="empty-hint">
              {search ? 'No one matches that search.' : 'No other users have signed up yet.'}
            </p>
          ) : (
            users.map((person) => (
              <button
                key={person.id}
                className={`user-option ${selected.includes(person.id) ? 'selected' : ''}`}
                onClick={() => toggle(person.id)}
              >
                <span className="avatar sm">{initials(person.display_name)}</span>
                <span>
                  <div style={{ fontWeight: 600, fontSize: 14 }}>{person.display_name}</div>
                  <div style={{ fontSize: 12.5, color: 'var(--ink-3)' }}>
                    @{person.username}
                  </div>
                </span>
                {selected.includes(person.id) && <span className="check">✓</span>}
              </button>
            ))
          )}
        </div>

        <div className="modal-footer">
          <button className="btn-ghost" onClick={onClose}>
            Cancel
          </button>
          <button className="btn-solid" onClick={handleCreate} disabled={!canSubmit}>
            {busy ? 'Creating…' : 'Start chat'}
          </button>
        </div>
      </div>
    </div>
  )
}
