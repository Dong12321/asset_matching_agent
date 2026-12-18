import { create } from 'zustand'
import { UserInfo, login as apiLogin, register as apiRegister, getCurrentUser } from '../api'

interface AuthState {
  user: UserInfo | null
  token: string | null
  isLoggedIn: boolean

  login: (username: string, password: string) => Promise<boolean>
  register: (username: string, password: string) => Promise<boolean>
  logout: () => void
  restoreSession: () => Promise<void>
}

export const useAuthStore = create<AuthState>((set) => ({
  user: null,
  token: localStorage.getItem('ama_token'),
  isLoggedIn: !!localStorage.getItem('ama_token'),

  login: async (username: string, password: string) => {
    try {
      const res = await apiLogin({ username, password })
      if (res.code === 200 && res.data) {
        localStorage.setItem('ama_token', res.data.token)
        set({ user: res.data.user, token: res.data.token, isLoggedIn: true })
        return true
      }
      return false
    } catch {
      return false
    }
  },

  register: async (username: string, password: string) => {
    try {
      const res = await apiRegister({ username, password })
      if (res.code === 200 && res.data) {
        localStorage.setItem('ama_token', res.data.token)
        set({ user: res.data.user, token: res.data.token, isLoggedIn: true })
        return true
      }
      return false
    } catch {
      return false
    }
  },

  logout: () => {
    localStorage.removeItem('ama_token')
    localStorage.removeItem('ama_user')
    set({ user: null, token: null, isLoggedIn: false })
  },

  restoreSession: async () => {
    const token = localStorage.getItem('ama_token')
    if (!token) return
    try {
      const res = await getCurrentUser()
      if (res.code === 200 && res.data?.user) {
        localStorage.setItem('ama_user', JSON.stringify(res.data.user))
        set({ user: res.data.user, token, isLoggedIn: true })
      } else {
        localStorage.removeItem('ama_token')
        set({ user: null, token: null, isLoggedIn: false })
      }
    } catch {
      // token 无效，清除
      localStorage.removeItem('ama_token')
      set({ user: null, token: null, isLoggedIn: false })
    }
  },
}))
