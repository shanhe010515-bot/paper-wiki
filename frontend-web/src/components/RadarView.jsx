import React from 'react'
import { Bookmark, ExternalLink, Radar } from 'lucide-react'
import { renderRichText } from '../lib/format'

export default function RadarView({ data, loading, onFetch, onBookmark, onDeepRead }) {
  const papers = (data && data.papers) || []

  return (
    <main className="flex-1 overflow-y-auto bg-canvas ink-canvas px-6 py-6 md:px-10 md:py-7">
      <div className="max-w-[1140px] mx-auto space-y-5">
        {loading ? (
          <div className="rounded-xl border border-line bg-surface ink-glass py-16 text-center">
            <Radar className="w-6 h-6 text-brand mx-auto mb-3 animate-spin" />
            <div className="text-sm font-semibold text-ink">正在拉取并筛选今日高质量论文...</div>
            <p className="text-xs text-muted mt-1">汇总预印本与顶会候选并 AI 评分排序（约 15~30 秒）</p>
          </div>
        ) : papers.length === 0 ? (
          <div className="rounded-xl border border-line bg-surface ink-glass py-16 px-6 text-center">
            <h3 className="text-base font-semibold text-ink mb-2">今日高质量论文雷达</h3>
            <p className="text-sm text-muted max-w-md mx-auto mb-5">
              汇总每日大厂前沿、arXiv 预印本与 CCF-A / 安全四大顶会论文，AI 自动评分排序并生成当日趋势综述。
            </p>
            <div className="flex items-center justify-center gap-2.5">
              <button
                onClick={() => onFetch('all')}
                className="h-9 px-4 rounded-lg bg-brand text-white text-xs font-medium hover:opacity-90"
              >
                综合拉取（预印本 + 顶会）
              </button>
              <button
                onClick={() => onFetch('venues')}
                className="h-9 px-4 rounded-lg border border-line bg-surface text-xs font-medium text-ink hover:bg-subtle"
              >
                仅拉取权威顶会
              </button>
            </div>
          </div>
        ) : (
          <>
            {data.daily_trend && (
              <div className="rounded-xl border border-line bg-surface ink-glass p-5 border-l-4 border-l-brand">
                <div className="text-xs font-semibold text-brand mb-1.5">今日前沿趋势综述</div>
                <p className="text-sm leading-7 text-ink">{renderRichText(data.daily_trend)}</p>
              </div>
            )}

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              {papers.map((p, idx) => {
                const link = p.pdf_url || (p.arxiv_id ? `https://arxiv.org/abs/${encodeURIComponent(p.arxiv_id)}` : '#')
                return (
                  <article
                    key={`${p.arxiv_id}-${idx}`}
                    className="rounded-xl border border-line bg-surface ink-glass p-5 flex flex-col hover:border-line-strong transition"
                  >
                    <div className="flex items-center justify-between gap-2 mb-2.5">
                      <div className="flex items-center gap-2 text-xs">
                        <span className="font-mono font-bold text-brand">
                          {String(idx + 1).padStart(2, '0')}
                        </span>
                        {p.ccf_rank && (
                          <span className="px-2 py-0.5 rounded bg-[var(--brand-soft)] text-brand font-semibold">
                            {p.ccf_rank}
                          </span>
                        )}
                        <span className="text-muted">{p.domain_tag || 'LLM'}</span>
                      </div>
                      <span className="font-mono text-xs font-semibold text-emerald bg-[var(--emerald-soft)] px-2 py-0.5 rounded">
                        {p.quality_score || '-'}/10
                      </span>
                    </div>

                    <h3 className="text-[15.5px] font-semibold text-ink leading-snug ink-serif">
                      {p.title_zh || p.title}
                    </h3>
                    <div className="text-xs text-muted mt-1 mb-2.5">
                      {p.title} {p.arxiv_id ? `· ${p.arxiv_id}` : ''}
                    </div>
                    <p className="text-[13.5px] leading-relaxed text-prose mb-3">
                      {renderRichText(p.one_liner)}
                    </p>
                    {p.why_read && (
                      <div className="text-xs leading-relaxed text-muted bg-subtle rounded-lg px-3 py-2.5 mb-4">
                        {renderRichText(p.why_read)}
                      </div>
                    )}
                    <div className="mt-auto pt-3 border-t border-line flex items-center justify-between gap-2">
                      <a
                        href={link}
                        target="_blank"
                        rel="noreferrer"
                        className="text-xs text-muted hover:text-ink inline-flex items-center gap-1"
                      >
                        <span>原文 PDF</span>
                        <ExternalLink className="w-3 h-3" />
                      </a>
                      <div className="flex items-center gap-2">
                        <button
                          onClick={() => onBookmark(p)}
                          className="h-7 px-2.5 rounded-lg border border-line text-xs text-ink hover:bg-subtle inline-flex items-center gap-1"
                        >
                          <Bookmark className="w-3 h-3" />
                          <span>收藏</span>
                        </button>
                        <button
                          onClick={() => onDeepRead(p)}
                          className="h-7 px-3 rounded-lg bg-brand text-white text-xs font-medium hover:opacity-90"
                        >
                          进入精读
                        </button>
                      </div>
                    </div>
                  </article>
                )
              })}
            </div>
          </>
        )}
      </div>
    </main>
  )
}
