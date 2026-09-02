import { resolve } from 'node:path'

const testNodeModules = process.env.RESEARCH_TEST_NODE_MODULES

if (!testNodeModules) {
  throw new Error('RESEARCH_TEST_NODE_MODULES must point to the focused test runtime')
}

const dependency = packagePath => resolve(testNodeModules, packagePath)

export default {
  resolve: {
    alias: [
      { find: '@', replacement: resolve(import.meta.dirname, 'src') },
      { find: 'react/jsx-runtime', replacement: dependency('react/jsx-runtime.js') },
      { find: 'react/jsx-dev-runtime', replacement: dependency('react/jsx-dev-runtime.js') },
      { find: 'react', replacement: dependency('react') },
      { find: 'react-dom', replacement: dependency('react-dom') },
      { find: 'nanostores', replacement: dependency('nanostores') },
      { find: '@nanostores/react', replacement: dependency('@nanostores/react') },
      { find: '@testing-library/react', replacement: dependency('@testing-library/react') },
      { find: '@copilotkit/react-core', replacement: resolve(import.meta.dirname, 'src/app/research/test-support/copilotkit-react-core.mjs') }
    ]
  },
  test: {
    environment: 'jsdom'
  }
}
