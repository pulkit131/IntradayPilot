import { createClient } from '@supabase/supabase-js'

export let authConfigured = false
export let supabase: ReturnType<typeof createClient> | null = null
export let authSetupMessage = ''

export async function initializeAuth(): Promise<void> {
  let url = import.meta.env.VITE_SUPABASE_URL
  let anonKey = import.meta.env.VITE_SUPABASE_ANON_KEY
  authSetupMessage = ''

  if (!url || !anonKey) {
    try {
      const response = await fetch('/api/public-config')
      if (response.ok) {
        const config = await response.json() as { supabase_url?: string; supabase_anon_key?: string }
        url ||= config.supabase_url
        anonKey ||= config.supabase_anon_key
      } else {
        const body = await response.json().catch(() => ({})) as { detail?: string }
        authSetupMessage = body.detail ?? `Backend configuration request failed (HTTP ${response.status}).`
      }
    } catch (error) {
      authSetupMessage = error instanceof Error
        ? `Could not reach backend auth configuration: ${error.message}`
        : 'Could not reach backend auth configuration.'
    }
  }

  authConfigured = Boolean(url && anonKey)
  supabase = url && anonKey ? createClient(url, anonKey) : null
  if (!authConfigured && !authSetupMessage) {
    authSetupMessage = 'Set SUPABASE_URL and SUPABASE_ANON_KEY for the backend in Vercel, then redeploy.'
  }
}
