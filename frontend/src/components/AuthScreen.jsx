import { useState } from 'react'
import { api } from '../api'

export default function AuthScreen({ onAuthenticated }) {
  const [mode, setMode] = useState('login')
  const [form, setForm] = useState({
    username: '',
    email: '',
    password: '',
    display_name: '',
  })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const isRegister = mode === 'register'
  const update = (key) => (event) =>
    setForm((prev) => ({ ...prev, [key]: event.target.value }))

  async function handleSubmit(event) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      const result = isRegister
        ? await api.register({
            username: form.username.trim(),
            email: form.email.trim(),
            password: form.password,
            display_name: form.display_name.trim() || undefined,
          })
        : await api.login(form.username.trim(), form.password)
      onAuthenticated(result)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="auth-screen">
      <form className="auth-card" onSubmit={handleSubmit}>
        <div className="auth-brand">ConvoSphere</div>
        <p className="auth-tagline">
          {isRegister ? 'Create an account to start talking.' : 'Sign in to your conversations.'}
        </p>

        {error && <div className="error-banner">{error}</div>}

        <div className="field">
          <label htmlFor="username">{isRegister ? 'Username' : 'Username or email'}</label>
          <input
            id="username"
            value={form.username}
            onChange={update('username')}
            autoComplete="username"
            required
          />
        </div>

        {isRegister && (
          <>
            <div className="field">
              <label htmlFor="email">Email</label>
              <input
                id="email"
                type="email"
                value={form.email}
                onChange={update('email')}
                autoComplete="email"
                required
              />
            </div>
            <div className="field">
              <label htmlFor="display_name">Display name (optional)</label>
              <input
                id="display_name"
                value={form.display_name}
                onChange={update('display_name')}
                autoComplete="name"
              />
            </div>
          </>
        )}

        <div className="field">
          <label htmlFor="password">Password</label>
          <input
            id="password"
            type="password"
            value={form.password}
            onChange={update('password')}
            autoComplete={isRegister ? 'new-password' : 'current-password'}
            minLength={isRegister ? 8 : undefined}
            required
          />
        </div>

        <button className="btn-primary" type="submit" disabled={busy}>
          {busy ? 'Working…' : isRegister ? 'Create account' : 'Sign in'}
        </button>

        <p className="auth-switch">
          {isRegister ? 'Already have an account?' : 'New here?'}{' '}
          <button
            type="button"
            onClick={() => {
              setMode(isRegister ? 'login' : 'register')
              setError('')
            }}
          >
            {isRegister ? 'Sign in' : 'Create one'}
          </button>
        </p>
      </form>
    </div>
  )
}
