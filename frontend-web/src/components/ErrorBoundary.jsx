import React from 'react'

export default class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props)
    this.state = { hasError: false, message: '' }
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, message: error?.message || '页面渲染异常' }
  }

  componentDidCatch(error, info) {
    console.error('[PaperWiki ErrorBoundary]', error, info)
  }

  render() {
    if (!this.state.hasError) return this.props.children
    return (
      <div className="h-screen w-screen flex items-center justify-center bg-canvas text-ink p-6">
        <div className="max-w-md w-full rounded-2xl border border-line bg-surface p-7 shadow-lg space-y-4 text-center">
          <div className="text-base font-semibold text-ink">页面模块出现异常</div>
          <p className="text-xs text-muted font-mono break-all bg-subtle rounded-lg p-3">
            {this.state.message}
          </p>
          <div className="flex items-center justify-center gap-2.5 pt-1">
            <button
              onClick={() => {
                this.setState({ hasError: false, message: '' })
                window.location.hash = '#/feed/all'
              }}
              className="h-9 px-4 rounded-lg bg-brand text-white text-xs font-medium hover:opacity-90 transition"
            >
              返回发现流
            </button>
            <button
              onClick={() => window.location.reload()}
              className="h-9 px-4 rounded-lg border border-line text-xs text-prose hover:bg-subtle transition"
            >
              刷新页面
            </button>
          </div>
        </div>
      </div>
    )
  }
}
