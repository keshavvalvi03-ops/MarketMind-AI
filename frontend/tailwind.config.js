/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  darkMode: 'media',
  theme: {
    extend: {
      colors: {
        // MarketMind palette: deep ink for data, tide teal for signal, ember for alerts.
        ink: {
          DEFAULT: '#172033',
          soft: '#4A5568',
          faint: '#8A94A6',
        },
        surface: {
          DEFAULT: '#F6F7F9',
          raised: '#FFFFFF',
          line: '#E3E7EE',
        },
        tide: {
          50: '#EEF8F7',
          100: '#D3EEEB',
          500: '#14857A',
          600: '#0F766E',
          700: '#0B5C56',
        },
        ember: {
          100: '#FCEBD9',
          500: '#C2610C',
          600: '#A4500A',
        },
      },
      fontFamily: {
        sans: ['"Instrument Sans"', 'ui-sans-serif', 'system-ui', 'sans-serif'],
      },
      fontSize: {
        // Modular scale (~1.25) for a data-dense UI
        xs: ['0.75rem', { lineHeight: '1rem' }],
        sm: ['0.875rem', { lineHeight: '1.3rem' }],
        base: ['1rem', { lineHeight: '1.55rem' }],
        lg: ['1.25rem', { lineHeight: '1.75rem' }],
        xl: ['1.563rem', { lineHeight: '2rem' }],
        '2xl': ['1.953rem', { lineHeight: '2.3rem' }],
        '3xl': ['2.441rem', { lineHeight: '2.75rem' }],
      },
      borderRadius: {
        panel: '10px',
      },
      boxShadow: {
        panel: '0 1px 0 rgba(23, 32, 51, 0.06)',
      },
    },
  },
  plugins: [],
};
