import { createRequire } from 'node:module'
import { describe, expect, it } from 'vitest'

type Braces = {
  parse: (pattern: string) => unknown
  compile: (pattern: unknown) => string
  expand: (pattern: unknown) => string[]
  stringify: (pattern: unknown) => string
}

function loadBraces(dependencies: string[]): Braces {
  let require = createRequire(import.meta.url)
  for (const dependency of dependencies) {
    require = createRequire(require.resolve(dependency))
  }
  return require('braces') as Braces
}

const consumers = [
  { name: 'ESLint', dependencies: ['@vue/eslint-config-typescript', 'fast-glob', 'micromatch'] },
  { name: 'lint-staged', dependencies: ['lint-staged', 'micromatch'] },
]

// GHSA-vfj7-8cjw-p6xm: verify the package actually loaded by both development tools.
for (const { name, dependencies } of consumers) {
  describe(`${name} brace pattern safety`, () => {
    const braces = loadBraces(dependencies)
    const methods = ['compile', 'expand', 'stringify'] as const

    for (const method of methods) {
      for (const [open, close] of [
        ['{', '}'],
        ['(', ')'],
      ] as const) {
        it(`${method} rejects deeply nested ${open}${close} strings before exhausting the stack`, () => {
          const pattern = open.repeat(4000) + 'a' + close.repeat(4000)
          expect(() => braces[method](pattern)).toThrowError(
            new SyntaxError('Pattern nesting depth exceeds 100'),
          )
        })
      }

      it(`${method} also bounds traversal of a supplied AST`, () => {
        const ast = braces.parse('{'.repeat(4000) + 'a' + '}'.repeat(4000))
        expect(() => braces[method](ast)).toThrowError(
          new SyntaxError('Pattern nesting depth exceeds 100'),
        )
      })
    }

    it('preserves normal nested glob compilation, expansion and stringification', () => {
      const pattern = 'src/{components,features/{auth,config}}/*.{ts,vue}'
      expect(braces.compile(pattern)).toBe('src/(components|features/(auth|config))/*.(ts|vue)')
      expect(braces.expand(pattern)).toEqual([
        'src/components/*.ts',
        'src/components/*.vue',
        'src/features/auth/*.ts',
        'src/features/auth/*.vue',
        'src/features/config/*.ts',
        'src/features/config/*.vue',
      ])
      expect(braces.stringify(braces.parse(pattern))).toBe(pattern)
    })
  })
}
