import { create } from 'zustand'
import { ModelOption, ModelConfig, getModels, updateModelConfig } from '../api'

interface ModelState {
  models: ModelOption[]
  current: ModelConfig
  isLoaded: boolean
  isExpanded: boolean

  loadModels: () => Promise<void>
  setModel: (modelId: string) => Promise<void>
  setTemperature: (temperature: number) => void
  setMaxTokens: (maxTokens: number) => void
  flushConfig: () => Promise<void>
  toggleExpanded: () => void
}

let debounceTimer: ReturnType<typeof setTimeout> | null = null

export const useModelStore = create<ModelState>((set, get) => ({
  models: [],
  current: {
    model: '',
    temperature: 0.6,
    max_tokens: 4096,
  },
  isLoaded: false,
  isExpanded: false,

  loadModels: async () => {
    try {
      const res = await getModels()
      set({ models: res.models, current: res.current, isLoaded: true })
    } catch (e) {
      set({ isLoaded: false })
      console.error('Failed to load models:', e)
    }
  },

  setModel: async (modelId: string) => {
    const { current } = get()
    const prevModel = current.model
    set({ current: { ...current, model: modelId } })
    try {
      const updated = await updateModelConfig({ model: modelId })
      set({ current: updated })
    } catch (e) {
      console.error('Failed to set model:', e)
      const { current: cur } = get()
      set({ current: { ...cur, model: prevModel } })
    }
  },

  setTemperature: (temperature: number) => {
    const { current } = get()
    set({ current: { ...current, temperature } })
    if (debounceTimer) clearTimeout(debounceTimer)
    debounceTimer = setTimeout(() => get().flushConfig(), 500)
  },

  setMaxTokens: (maxTokens: number) => {
    const { current } = get()
    set({ current: { ...current, max_tokens: maxTokens } })
    if (debounceTimer) clearTimeout(debounceTimer)
    debounceTimer = setTimeout(() => get().flushConfig(), 500)
  },

  flushConfig: async () => {
    const { current } = get()
    try {
      const updated = await updateModelConfig({ temperature: current.temperature, max_tokens: current.max_tokens })
      set({ current: updated })
    } catch (e) {
      console.error('Failed to flush config:', e)
    }
  },

  toggleExpanded: () => set((s) => ({ isExpanded: !s.isExpanded })),
}))
