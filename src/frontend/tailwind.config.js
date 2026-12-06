/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{vue,ts}'],
  theme: {
    extend: {
      colors: {
        // 阳光活力橙：主行动色（原企业蓝已彻底移除）
        brand: {
          50: '#FFF4E8',
          100: '#FFE7CD',
          200: '#FFD3A6',
          300: '#FFB877',
          400: '#FF9E4D',
          500: '#FF8A2B',
          600: '#FF7226',
          700: '#D95B16',
          800: '#B44A12',
          900: '#8E3A0E',
        },
        // 暖奶油底与绘本卡片表面
        cream: {
          50: '#FFFDF9',
          100: '#FFF9EE',
          200: '#FFF3DF',
          300: '#FFE9C9',
          400: '#FDE3B8',
          500: '#F5E6D3',
        },
        // 暖深咖文字梯度
        ink: {
          DEFAULT: '#3B2F2F',
          soft: '#5B4636',
          muted: '#7C6A5B',
          faint: '#A89684',
        },
        // 星球天空蓝（次行动）
        planet: {
          50: '#EBF6FF',
          100: '#D8EEFF',
          200: '#B6DFFF',
          300: '#8ACBFF',
          400: '#5FB4FF',
          500: '#38A1FF',
          600: '#1C7ED6',
          700: '#1668B4',
        },
        // 苹果薄荷绿（成功/通关）
        mint: {
          50: '#E7FAEE',
          100: '#D2F5E0',
          500: '#34C759',
          600: '#229A42',
          700: '#1B7C36',
        },
        // 草莓红（删除/警示）
        berry: {
          50: '#FFEAEE',
          100: '#FFD6DD',
          500: '#FF5C72',
          600: '#E8475E',
          700: '#D6384E',
        },
      },
      fontFamily: {
        sans: [
          '"PingFang SC"',
          '"Hiragino Maru Gothic ProN"',
          '"YouYuan"',
          '"Microsoft YaHei Rounded"',
          '"Hiragino Sans GB"',
          '"Microsoft YaHei"',
          'system-ui',
          '-apple-system',
          'sans-serif',
        ],
      },
      boxShadow: {
        // 绘本卡片暖色立体托底
        card: '0 6px 0 rgba(245, 180, 100, 0.16)',
        soft: '0 2px 0 rgba(245, 180, 100, 0.14), 0 14px 28px -22px rgba(122, 82, 44, 0.3)',
        lift: '0 4px 0 rgba(245, 180, 100, 0.18), 0 26px 48px -28px rgba(122, 82, 44, 0.36)',
        jelly: '0 4px 0 rgba(217, 91, 22, 0.28)',
      },
      borderRadius: {
        '4xl': '2rem',
      },
    },
  },
  plugins: [],
}
