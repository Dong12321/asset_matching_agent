import { useRef, useEffect } from 'react'
import { useChatStore } from '../stores/chatStore'
import ChatMessage from './ChatMessage'
import ChatInput from './ChatInput'
import StreamingIndicator from './StreamingIndicator'
import { Bot } from 'lucide-react'

export default function ChatArea() {
  const messages = useChatStore((s) => s.messages)
  const isStreaming = useChatStore((s) => s.isStreaming)
  const stoppedMidStream = useChatStore((s) => s.stoppedMidStream)
  const currentConversationId = useChatStore((s) => s.currentConversationId)    
  const messagesEndRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, isStreaming])

  const lastAssistantIdx = [...messages].reverse().findIndex((m) => m.role === 'assistant')
  const lastAssistantRealIdx = lastAssistantIdx >= 0 ? messages.length - 1 - lastAssistantIdx : -1

  return (
    <div className="flex-1 flex flex-col bg-slate-50">
      {currentConversationId || messages.length > 0 ? (
        <div className="flex-1 overflow-y-auto scrollbar-thin px-4 py-6">       
          <div className="max-w-3xl mx-auto space-y-4">
            {messages.map((msg, idx) => (
              <ChatMessage 
                key={msg.id || idx} 
                message={msg} 
                isLastAssistant={idx === lastAssistantRealIdx}
                stoppedMidStream={stoppedMidStream}
              />
            ))}
            {isStreaming && <StreamingIndicator />}
            <div ref={messagesEndRef} />
          </div>
        </div>
      ) : (
        <div className="flex-1 flex flex-col items-center justify-center">      
          <div className="w-16 h-16 rounded-2xl bg-indigo-100 flex items-center justify-center mb-4">
            <Bot size={32} className="text-indigo-600" />
          </div>
          <h2 className="text-xl font-semibold text-slate-800 mb-2">家居资产搭配系统</h2>
          <p className="text-slate-500 text-sm mb-6">基于VL打标 + 向量检索 + Agent推理的智能搭配</p>
          <div className="grid grid-cols-2 gap-3 max-w-md mb-8">
            {[
              '客厅要温暖柔软一点，有宝宝',
              '想要极简冷淡风，只要黑白灰',
              '沙发要防抓，方便扫地机器人',
              '带点金色边框的轻奢质感',
            ].map((q) => (
              <button
                key={q}
                className="px-4 py-3 text-sm text-left rounded-lg border border-slate-200 hover:border-indigo-300 hover:bg-indigo-50 transition-colors text-slate-600"
                onClick={() => useChatStore.getState().sendMessage(q)}
              >
                {q}
              </button>
            ))}
          </div>
        </div>
      )}
      <ChatInput />
    </div>
  )
}
