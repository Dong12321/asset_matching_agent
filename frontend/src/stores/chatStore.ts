import { create } from 'zustand'
import {
  ConversationInfo,
  MessageInfo,
  StepInfo,
  ReferenceInfo,
  listConversations,
  createConversation,
  deleteConversation,
  getMessages,
  streamChat,
  streamChatWithImages,
} from '../api'
import type { PendingImage } from '../components/ChatInput'

interface ChatState {
  conversations: ConversationInfo[]
  currentConversationId: string | null
  messages: MessageInfo[]
  isStreaming: boolean
  streamingContent: string
  streamingSteps: StepInfo[]
  streamingReferences: ReferenceInfo[]
  abortController: AbortController | null
  stoppedMidStream: boolean

  loadConversations: () => Promise<void>
  selectConversation: (id: string) => Promise<void>
  newConversation: () => Promise<void>
  removeConversation: (id: string) => Promise<void>
  sendMessage: (query: string, images?: PendingImage[]) => Promise<void>
  addSystemMessage: (content: string) => void
  stopStreaming: () => void
}

export const useChatStore = create<ChatState>((set, get) => ({
  conversations: [],
  currentConversationId: null,
  messages: [],
  isStreaming: false,
  streamingContent: '',
  streamingSteps: [],
  streamingReferences: [],
  abortController: null,
  stoppedMidStream: false,

  loadConversations: async () => {
    try {
      const convs = await listConversations()
      set({ conversations: convs })
    } catch (e) {
      console.error('Failed to load conversations:', e)
    }
  },

  selectConversation: async (id: string) => {
    const { currentConversationId, isStreaming, abortController } = get()
    if (id === currentConversationId) return
    if (isStreaming && abortController) {
      abortController.abort()
      set({ isStreaming: false, streamingContent: '', streamingSteps: [], streamingReferences: [], abortController: null })
    }
    try {
      const msgs = await getMessages(id)
      set({ currentConversationId: id, messages: msgs })
    } catch (e) {
      console.error('Failed to load messages:', e)
    }
  },

  newConversation: async () => {
    const { isStreaming, abortController } = get()
    if (isStreaming && abortController) {
      abortController.abort()
    }
    set({
      currentConversationId: null,
      messages: [],
      isStreaming: false,
      streamingContent: '',
      streamingSteps: [],
      streamingReferences: [],
      abortController: null,
    })
  },

  removeConversation: async (id: string) => {
    try {
      await deleteConversation(id)
      const { conversations, currentConversationId } = get()
      const remaining = conversations.filter((c) => c.id !== id)
      set({
        conversations: remaining,
        currentConversationId: currentConversationId === id ? null : currentConversationId,
        messages: currentConversationId === id ? [] : get().messages,
      })
    } catch (e) {
      console.error('Failed to delete conversation:', e)
    }
  },

  addSystemMessage: (content: string) => {
    const { messages, currentConversationId } = get()
    const systemMsg: MessageInfo = {
      id: `temp_system_${Date.now()}`,
      conversation_id: currentConversationId || '',
      role: 'assistant',
      content: content,
      steps: [],
      references: [],
      created_at: new Date().toISOString(),
    }
    set({ messages: [...messages, systemMsg] })
  },

  sendMessage: async (query: string, images?: PendingImage[]) => {
    const { currentConversationId, messages, isStreaming } = get()
    if (isStreaming) return

    const hasImages = images && images.length > 0

    // 用户消息：先用 blob URL 临时展示
    const userMsg: MessageInfo = {
      id: `temp_user_${Date.now()}`,
      conversation_id: currentConversationId || '',
      role: 'user',
      content: query,
      images: hasImages ? images!.map((img) => img.preview) : undefined,
      steps: [],
      references: [],
      created_at: new Date().toISOString(),
    }

    const assistantMsg: MessageInfo = {
      id: `temp_assistant_${Date.now()}`,
      conversation_id: currentConversationId || '',
      role: 'assistant',
      content: '',
      steps: [],
      references: [],
      created_at: new Date().toISOString(),
    }

    set({
      messages: [...messages, userMsg, assistantMsg],
      isStreaming: true,
      streamingContent: '',
      streamingSteps: [],
      streamingReferences: [],
      abortController: new AbortController(),
    })

    let convId = currentConversationId
    if (!convId) {
      try {
        const title = query.slice(0, 30) || '图片对话'
        const conv = await createConversation(title)
        convId = conv.id
        const { conversations } = get()
        set({
          conversations: [conv, ...conversations],
          currentConversationId: conv.id,
          messages: get().messages.map((m) => ({ ...m, conversation_id: conv.id! })),
        })
      } catch (e) {
        console.error('Failed to create conversation:', e)
      }
    }

    try {
      const { abortController } = get()
      const signal = abortController?.signal

      let stream: AsyncGenerator<{ type: string; data?: Record<string, unknown>; delta?: string; message?: string; content?: string; tool_name?: string; result?: Record<string, any> }>

      if (hasImages) {
        stream = streamChatWithImages({
          conversation_id: convId!,
          content: query,
          images: images!,
          signal,
        })
      } else {
        const history = messages.map((m) => ({ role: m.role, content: m.content }))
        stream = streamChat({
          query,
          conversation_id: convId || undefined,
          conversation_history: history,
          max_rounds: 10,
          signal,
        })
      }

      let fullContent = ''
      let toolCallInfo = ''

      for await (const event of stream) {
        const { type } = event

        if (type === 'content_delta') {
          fullContent += (event.delta as string) || ''
          set({ streamingContent: fullContent })
        } else if (type === 'thinking') {
          // LLM 在工具调用前的思考过程，不展示给用户
        } else if (type === 'reference_image_understanding') {
          const result = (event.result || {}) as Record<string, any>
          const features = [
            result.furniture_type,
            result.style,
            ...(Array.isArray(result.dominant_colors) ? result.dominant_colors.slice(0, 1) : []),
            ...(Array.isArray(result.dominant_materials) ? result.dominant_materials.slice(0, 1) : []),
          ].filter(Boolean)
          toolCallInfo = features.length
            ? `\n\n🖼️ 已识别参考图：${features.join(' · ')}`
            : '\n\n🖼️ 正在分析参考图…'
          set({ streamingContent: fullContent + toolCallInfo })
        } else if (type === 'reference_image_warning') {
          toolCallInfo = `\n\n⚠️ ${event.message || '参考图识别不稳定，已使用文字需求继续。'}`
          set({ streamingContent: fullContent + toolCallInfo })
        } else if (type === 'tool_call_start') {
          toolCallInfo = `\n\n🔧 正在调用工具: ${event.tool_name}...`
          set({ streamingContent: fullContent + toolCallInfo })
        } else if (type === 'tool_call_result') {
          const result = event.result as Record<string, any>
          if (result.error) {
            toolCallInfo = `\n\n❌ 工具调用失败: ${result.error}`
          } else {
            toolCallInfo = `\n\n✅ 工具调用完成: ${event.tool_name}`
            // 替换资产或重建场景成功后，自动刷新户型图状态
            if (['replace_asset', 'build_scene', 'style_match'].includes(String(event.tool_name)) && result.status === 'success' && convId) {
              try {
                const { useFloorPlanStore } = await import('./floorPlanStore')
                useFloorPlanStore.getState().loadStatus(convId)
              } catch { /* ignore */ }
            }
          }
          set({ streamingContent: fullContent + toolCallInfo })
        } else if (type === 'complete') {
          if (event.content) fullContent = event.content as string
          set({ streamingContent: fullContent })
        } else if (type === 'error') {
          fullContent += `\n\n[错误: ${event.message}]`
          set({ streamingContent: fullContent })
        }
      }

      // 流完成后，从服务器重新拉取消息（获取持久化的图片 URL）
      if (convId) {
        try {
          const serverMessages = await getMessages(convId)
          set({ messages: serverMessages })
        } catch {
          // 拉取失败时用本地消息
          const currentMessages = get().messages
          const lastIdx = currentMessages.length - 1
          if (lastIdx >= 0) {
            const updated = [...currentMessages]
            updated[lastIdx] = { ...updated[lastIdx], content: fullContent }
            set({ messages: updated })
          }
        }
      } else {
        const currentMessages = get().messages
        const lastIdx = currentMessages.length - 1
        if (lastIdx >= 0) {
          const updated = [...currentMessages]
          updated[lastIdx] = { ...updated[lastIdx], content: fullContent }
          set({ messages: updated })
        }
      }
    } catch (e) {
      console.error('Stream error:', e)
      const currentMessages = get().messages
      const lastIdx = currentMessages.length - 1
      if (lastIdx >= 0) {
        const updated = [...currentMessages]
        updated[lastIdx] = { ...updated[lastIdx], content: get().streamingContent || '回答生成失败，请重试。' }
        set({ messages: updated })
      }
    } finally {
      set({ isStreaming: false, streamingContent: '', streamingSteps: [], streamingReferences: [], stoppedMidStream: false })
      get().loadConversations()
    }
  },

  stopStreaming: () => {
    const { abortController, streamingContent, messages } = get()
    if (abortController) abortController.abort()

    const lastIdx = messages.length - 1
    if (lastIdx >= 0) {
      const updated = [...messages]
      updated[lastIdx] = { ...updated[lastIdx], content: streamingContent || '(对话已暂停)' }
      set({ messages: updated })
    }

    set({ isStreaming: false, streamingContent: '', streamingSteps: [], streamingReferences: [], abortController: null, stoppedMidStream: true })
  },
}))
