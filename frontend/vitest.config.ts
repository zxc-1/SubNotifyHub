/// <reference types="vitest" />
import { defineConfig, mergeConfig } from 'vitest/config'
import viteConfig from './vite.config'

// Coverage 范围用白名单：只统计当前确实有 Vitest 单测的源文件，
// 阈值固定在 60% 保证测试质量不退化。新增源文件时若希望纳入门禁，
// 需在此处显式加进 `include`；未在白名单的业务组件由 Playwright E2E 覆盖。
export default mergeConfig(
  viteConfig,
  defineConfig({
    test: {
      environment: 'jsdom',
      environmentOptions: {
        jsdom: {
          url: 'http://localhost:18001/',
        },
      },
      globals: true,
      include: ['tests/unit/**/*.{test,spec}.ts'],
      coverage: {
        provider: 'v8',
        reporter: ['text', 'html', 'lcov'],
        include: [
          'src/api/client.ts',
          'src/components/CmdPalette.vue',
          'src/components/ConfirmDialog.vue',
          'src/components/Drawer.vue',
          'src/components/FilterChip.vue',
          'src/components/Modal.vue',
          'src/composables/useApi.ts',
          'src/composables/useCmdPalette.ts',
          'src/composables/useConfirm.ts',
          'src/composables/useDebounce.ts',
          'src/composables/useTheme.ts',
          'src/composables/useWebSocket.ts',
          'src/features/auth/components/WarpIntro.vue',
          'src/features/config/fieldRegistry.ts',
          'src/features/config/store.ts',
          'src/features/config/utils.ts',
          'src/features/crawler/store.ts',
          'src/features/crawler/utils.ts',
          'src/features/dashboard/api.ts',
          'src/features/dashboard/store.ts',
          'src/features/dedup/api.ts',
          'src/features/dedup/store.ts',
          'src/features/hotlist/store.ts',
          'src/features/rapid/store.ts',
          'src/utils/debounce.ts',
          'src/utils/format.ts',
        ],
        exclude: ['src/types/**', '**/__tests__/**'],
        thresholds: {
          lines: 60,
          functions: 60,
          statements: 60,
          branches: 60,
        },
      },
    },
  }),
)
