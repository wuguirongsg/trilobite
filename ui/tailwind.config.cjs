/**
 * ink 设计令牌 → Tailwind 颜色。
 *
 * 变量值是不透明 hex，Tailwind 无法给 `var(--x)` 套 alpha，所以 `bg-primary/10`
 * 这类带修饰符的类名一直是空操作（不产出任何规则）。
 * 这里按是否带修饰符分流：不带修饰符仍原样输出 `var(--ink-*)`，行为与改动前完全
 * 一致；带 `/NN` 时用 color-mix 求混合色。旧 WebView 若不支持 color-mix，受影响的
 * 也只是这些本来就无效的淡色类，不会把正常颜色弄坏。
 */
const ink = (token) => ({ opacityValue }) => {
  // Tailwind 对未带修饰符的类也会传 `var(--tw-*-opacity, 1)`，只有真的写了 /NN
  // 才会传具体数值，据此区分两种路径。
  const explicit = opacityValue !== undefined && !String(opacityValue).startsWith('var(--tw-');
  return explicit
    ? `color-mix(in srgb, var(--ink-${token}) calc(${opacityValue} * 100%), transparent)`
    : `var(--ink-${token})`;
};

/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    './index.html',
    './src/**/*.{js,ts,jsx,tsx}',
    '../plugins/*/src/**/*.{js,ts,jsx,tsx}',
  ],
  darkMode: 'class',
  corePlugins: {
    preflight: false,
  },
  theme: {
    extend: {
      colors: {
        primary: ink('primary'),
        'on-primary': ink('on-primary'),
        'primary-container': ink('primary-container'),
        'on-primary-container': ink('on-primary-container'),
        'primary-fixed-dim': ink('primary-fixed-dim'),
        secondary: ink('secondary'),
        'on-secondary': ink('on-secondary'),
        'secondary-container': ink('secondary-container'),
        tertiary: ink('tertiary'),
        'on-tertiary': ink('on-tertiary'),
        background: ink('background'),
        'on-background': ink('on-background'),
        surface: ink('surface'),
        'surface-dim': ink('surface-dim'),
        'surface-container-lowest': ink('surface-container-lowest'),
        'surface-container-low': ink('surface-container-low'),
        'surface-container': ink('surface-container'),
        'surface-container-high': ink('surface-container-high'),
        'surface-container-highest': ink('surface-container-highest'),
        'on-surface': ink('on-surface'),
        'on-surface-variant': ink('on-surface-variant'),
        outline: ink('outline'),
        'outline-variant': ink('outline-variant'),
        error: ink('error'),
        cyber: {
          black: '#070A0E',
          darker: '#0B1017',
          dark: '#101721',
          panel: '#151D2A',
          card: '#1A2433',
          border: 'rgba(0, 255, 157, 0.15)',
          borderDim: 'rgba(255, 255, 255, 0.08)',
          green: '#00FF9D',
          greenGlow: 'rgba(0, 255, 157, 0.35)',
          cyan: '#00E5FF',
          amber: '#FFB800',
          purple: '#A855F7',
          muted: '#64748B',
          text: '#E2E8F0',
        },
      },
      fontFamily: {
        // 走 CSS 变量（定义在 App.css 的 :root）。默认值等于改动前的原栈；
        // Windows 由 `:root[data-platform="windows"]` 覆盖成系统原生字，其它平台渲染结果不变。
        display: ['var(--tlb-font-display)'],
        sans: ['var(--tlb-font-sans)'],
        serif: ['var(--tlb-font-serif)'],
        mono: ['var(--tlb-font-mono)'],
      },
      borderRadius: {
        sm: '0.125rem',
        DEFAULT: '0.25rem',
        md: '0.375rem',
        lg: '0.5rem',
        xl: '0.75rem',
        '2xl': '1rem',
        full: '9999px',
      },
      // 字号阶梯（根字号 14px，故 text-xs = 10.5px、text-sm = 12.25px）：
      //   10px  text-2xs / text-[10px]   ← 可读下限，不再使用更小字号
      //   10.5  text-xs
      //   11px  text-[11px]
      //   12px  text-[12px]  ｜ 12.25 text-sm
      //   13px  text-[13px]
      // 新增界面文字优先用语义 token；text-[9px] 已于 2026-11 收口到 10px
      // （见 App.css「排版基线 A/B」两段：标签字距/对比度、小字对比度下限）。
      fontSize: {
        '2xs': ['10px', { lineHeight: '14px' }],
      },
    },
  },
  plugins: [],
};
