import { useEffect } from 'react'
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import { useAuthStore } from './stores/authStore'
import { useChatStore } from './stores/chatStore'
import LoginPage from './pages/LoginPage'
import ChatPage from './pages/ChatPage'
import ApiFlowDebugPage from './pages/ApiFlowDebugPage'

function ProtectedRoute({ children }: { children: React.ReactNode }) {
  const isLoggedIn = useAuthStore((s) => s.isLoggedIn)
  if (!isLoggedIn) return <Navigate to="/login" replace />
  return <>{children}</>
}

function AuthRedirect({ children }: { children: React.ReactNode }) {
  const isLoggedIn = useAuthStore((s) => s.isLoggedIn)
  if (isLoggedIn) return <Navigate to="/" replace />
  return <>{children}</>
}

export default function App() {
  const restoreSession = useAuthStore((s) => s.restoreSession)
  const loadConversations = useChatStore((s) => s.loadConversations)
  const isLoggedIn = useAuthStore((s) => s.isLoggedIn)

  useEffect(() => {
    restoreSession()
  }, [restoreSession])

  useEffect(() => {
    if (isLoggedIn) loadConversations()
  }, [isLoggedIn, loadConversations])

  return (
    <BrowserRouter>
      <Routes>
        <Route
          path="/login"
          element={
            <AuthRedirect>
              <LoginPage />
            </AuthRedirect>
          }
        />
        <Route
          path="/"
          element={
            <ProtectedRoute>
              <ChatPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/debug"
          element={
            <ProtectedRoute>
              <ApiFlowDebugPage />
            </ProtectedRoute>
          }
        />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  )
}
