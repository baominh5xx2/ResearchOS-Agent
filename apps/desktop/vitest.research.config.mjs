/**
 * Focused, dependency-light runner for the typed Research gateway adapter.
 *
 * This intentionally avoids Desktop's full Vite config and jsdom dependencies,
 * so a clean checkout can execute the contract test with:
 *   npx --yes --package vitest@4.1.10 vitest run --config vitest.research.config.mjs src/api/research.test.ts
 */
export default {
  test: {
    environment: 'node'
  }
}
