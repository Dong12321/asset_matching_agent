import { MessageInfo } from '../api'
import { User, Bot, Copy, Check } from 'lucide-react'
import { useState, useCallback } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import Lightbox from './Lightbox'

/** 将图片 src 解析为可访问的完整 URL */
function resolveImageUrl(src: string): string {
  // blob / data / http(s) URL 直接使用
  if (src.startsWith('blob:') || src.startsWith('data:') || src.startsWith('http')) return src
  // 服务器相对路径（如 /api/v1/chat/images/xxx），直接使用
  return src
}

export default function ChatMessage({ message, isLastAssistant, stoppedMidStream }: { message: MessageInfo; isLastAssistant?: boolean; stoppedMidStream?: boolean }) {
  const isUser = message.role === 'user'
  const [copied, setCopied] = useState(false)
  const [lightboxSrc, setLightboxSrc] = useState<string | null>(null)

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(message.content)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      const ta = document.createElement('textarea')
      ta.value = message.content
      document.body.appendChild(ta)
      ta.select()
      document.execCommand('copy')
      document.body.removeChild(ta)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    }
  }

  const openLightbox = useCallback((src: string) => {
    setLightboxSrc(src)
  }, [])

  const closeLightbox = useCallback(() => {
    setLightboxSrc(null)
  }, [])

  return (
    <>
      <div className={`flex gap-3 ${isUser ? 'flex-row-reverse' : ''}`}>
        <div
          className={`flex-shrink-0 w-8 h-8 rounded-lg flex items-center justify-center ${
            isUser ? 'bg-indigo-100' : 'bg-emerald-100'
          }`}
        >
          {isUser ? <User size={16} className="text-indigo-600" /> : <Bot size={16} className="text-emerald-600" />}
        </div>

        <div className={`max-w-[80%] group ${isUser ? 'text-right' : ''}`}>
          <div
            className={`inline-block rounded-2xl px-4 py-2.5 text-sm leading-relaxed ${
              isUser
                ? 'bg-indigo-600 text-white rounded-tr-sm'
                : 'bg-white border border-slate-200 text-slate-800 rounded-tl-sm shadow-sm'
            }`}
          >
            {isUser ? (
              <>
                {message.images && message.images.length > 0 && (
                  <div className="flex gap-1.5 mb-2 flex-wrap">
                    {message.images.map((src, idx) => {
                      const url = resolveImageUrl(src)
                      return (
                        <img
                          key={idx}
                          src={url}
                          alt={`图片 ${idx + 1}`}
                          className="max-w-[200px] max-h-[150px] rounded-lg object-cover cursor-pointer hover:opacity-90 transition-opacity"
                          onClick={() => openLightbox(url)}
                          onContextMenu={(e) => e.stopPropagation()}
                        />
                      )
                    })}
                  </div>
                )}
                {message.content && <div className="whitespace-pre-wrap">{message.content}</div>}
              </>
            ) : (
              <>
                {message.images && message.images.length > 0 && (
                  <div className="grid grid-cols-1 gap-2 mb-2">
                    {message.images.map((src, idx) => {
                      const url = resolveImageUrl(src)
                      return (
                        <img
                          key={idx}
                          src={url}
                          alt={`渲染结果 ${idx + 1}`}
                          className="max-w-full rounded-lg cursor-pointer hover:opacity-90 transition-opacity"
                          onClick={() => openLightbox(url)}
                        />
                      )
                    })}
                  </div>
                )}
              <div className="prose prose-sm prose-slate max-w-none prose-headings:my-1 prose-headings:font-semibold prose-p:my-1 prose-ul:my-1 prose-ol:my-1 prose-li:my-0.5 prose-strong:text-slate-800 prose-code:text-indigo-600 prose-code:bg-indigo-50 prose-code:px-1 prose-code:rounded prose-table:text-xs prose-th:bg-slate-100 prose-th:px-2 prose-th:py-1 prose-td:px-2 prose-td:py-1 prose-table:border prose-th:border prose-td:border prose-border-slate-200">
                <ReactMarkdown
                  remarkPlugins={[remarkGfm]}
                  components={{
                    img: ({ src, alt, ...props }) => {
                      const url = src ? resolveImageUrl(src) : src
                      return (
                        <img
                          {...props}
                          src={url}
                          alt={alt || ''}
                          className="max-w-full rounded-lg cursor-pointer hover:opacity-90 transition-opacity"
                          onClick={() => url && openLightbox(url)}
                          onContextMenu={(e) => e.stopPropagation()}
                        />
                      )
                    },
                  }}
                >
                  {message.content}
                </ReactMarkdown>
              </div>
              </>
            )}
          </div>

          {!isUser && message.content && (
            <div className="mt-1 flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
              <button
                onClick={handleCopy}
                className="flex items-center gap-1 text-xs text-slate-400 hover:text-slate-600 transition-colors px-1.5 py-0.5 rounded hover:bg-slate-100"
                title="复制"
              >
                {copied ? <Check size={12} className="text-green-500" /> : <Copy size={12} />}
                {copied ? '已复制' : '复制'}
              </button>
            </div>
          )}

          {/* 中断标记 */}
          {!isUser && isLastAssistant && stoppedMidStream && (
            <div className="mt-2 flex items-center gap-1.5 text-xs text-amber-500">
              <span className="inline-block w-1.5 h-1.5 rounded-full bg-amber-400" />
              回答已中断
            </div>
          )}
        </div>
      </div>

      {/* Lightbox */}
      {lightboxSrc && (
        <Lightbox src={lightboxSrc} onClose={closeLightbox} />
      )}
    </>
  )
}
