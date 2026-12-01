import eslintConfigPrettier from 'eslint-config-prettier'
import globals from 'globals'
import tseslint from 'typescript-eslint'

// Set up like omnicompy's, without Vue: typescript-eslint's recommended
// rules, with formatting left to prettier.
export default tseslint.config(
  {
    ignores: [
      'dist/**',
      'build/**',
      'node_modules/**',
      'coverage-frontend/**',
      'playwright-report/**',
      'test-results/**',
      'var/**',
      // Generated from .sfc.html components.
      '**/*.sfc.html.d.ts',
    ],
  },
  ...tseslint.configs.recommended,
  {
    files: ['**/*.ts', '**/*.mts'],
    languageOptions: {
      globals: {
        ...globals.browser,
      },
    },
    rules: {
      // A leading underscore marks a parameter that's only there to hold its
      // position.
      '@typescript-eslint/no-unused-vars': [
        'error',
        { argsIgnorePattern: '^_' },
      ],
    },
  },
  {
    // Files that run in Node: the build and test tools.
    files: [
      '*.mts',
      '*.ts',
      '*.js',
      'scripts/**',
      'src/vite/**',
      'src/**/*.spec.ts',
      'src/coverage.fixture.ts',
    ],
    languageOptions: {
      globals: {
        ...globals.node,
      },
    },
  },
  eslintConfigPrettier,
)
