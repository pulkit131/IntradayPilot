import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'
import { initializeAuth } from './auth'
import './styles.css'
import './backtest.css'
import './auth.css'
import './header.css'

async function startApp() {
  await initializeAuth()
  ReactDOM.createRoot(document.getElementById('root')!).render(
    <React.StrictMode><App /></React.StrictMode>,
  )
}

void startApp()
