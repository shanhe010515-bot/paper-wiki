/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  darkMode: ['class', '[data-theme="dark"]'],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Inter"', '"Noto Sans SC"', '-apple-system', 'BlinkMacSystemFont', '"PingFang SC"', 'sans-serif'],
        serif: ['"Noto Serif SC"', '"Songti SC"', 'Georgia', 'serif'],
        mono: ['ui-monospace', 'SFMono-Regular', 'Menlo', 'monospace'],
      },
      colors: {
        canvas: 'var(--bg)',
        surface: 'var(--surface)',
        subtle: 'var(--surface-2)',
        rail: 'var(--rail-bg)',
        ink: 'var(--text)',
        prose: 'var(--prose)',
        muted: 'var(--muted)',
        brand: 'var(--brand)',
        emerald: 'var(--emerald)',
        line: 'var(--border)',
        'line-strong': 'var(--border-strong)',
      },
    },
  },
  plugins: [],
}
