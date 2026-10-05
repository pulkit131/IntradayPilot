import { useState, type FormEvent } from 'react'
import { ArrowRight, LockKeyhole, ShieldCheck } from 'lucide-react'
import { authConfigured, authSetupMessage, supabase } from './auth'

export default function AuthPage() {
  const [mode, setMode] = useState<'signin' | 'signup'>('signin')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!supabase) return
    setBusy(true)
    setMessage('')
    setError('')
    try {
      if (mode === 'signin') {
        const { error: authError } = await supabase.auth.signInWithPassword({ email, password })
        if (authError) throw authError
      } else {
        const { data, error: authError } = await supabase.auth.signUp({ email, password })
        if (authError) throw authError
        if (!data.session) setMessage('Check your email to confirm your account, then sign in.')
      }
    } catch (authError) {
      setError(authError instanceof Error ? authError.message : 'Authentication failed.')
    } finally {
      setBusy(false)
    }
  }

  return <main className="auth-shell"><section className="auth-card">
    <div className="auth-brand"><div className="brand-mark"><span/><span/><span/></div><div className="brand-copy"><b>market<span>desk</span></b><small>PRIVATE TRADING WORKSPACE</small></div></div>
    <div className="auth-icon"><LockKeyhole size={19}/></div>
    <h1>{authConfigured ? (mode === 'signin' ? 'Welcome back' : 'Create your account') : 'Authentication setup required'}</h1>
    <p>{authConfigured ? 'Sign in to access your private paper-trading journal and settings.' : 'Supabase authentication is not configured for this deployment.'}</p>
    {!authConfigured ? <div className="auth-setup-note"><b>Supabase setup</b><span>{authSetupMessage}</span><span>Use the public anon key only; never use a service-role key.</span></div> : <form className="auth-form" onSubmit={event => void submit(event)}>
      <label>Email<input type="email" autoComplete="email" required value={email} onChange={event => setEmail(event.target.value)} placeholder="you@example.com"/></label>
      <label>Password<input type="password" autoComplete={mode === 'signin' ? 'current-password' : 'new-password'} minLength={8} required value={password} onChange={event => setPassword(event.target.value)} placeholder="At least 8 characters"/></label>
      {error && <div className="auth-error" role="alert">{error}</div>}
      {message && <div className="auth-message" role="status">{message}</div>}
      <button className="paper-accept auth-submit" disabled={busy}>{busy ? 'Please wait…' : mode === 'signin' ? 'Sign in' : 'Create account'} {!busy && <ArrowRight size={15}/>}</button>
      <button className="auth-toggle" type="button" onClick={() => { setMode(mode === 'signin' ? 'signup' : 'signin'); setError(''); setMessage('') }}>{mode === 'signin' ? 'New here? Create an account' : 'Already have an account? Sign in'}</button>
    </form>}
    <div className="auth-privacy"><ShieldCheck size={15}/><span>Private journal · User-scoped database policies · Paper trading only</span></div>
  </section></main>
}
