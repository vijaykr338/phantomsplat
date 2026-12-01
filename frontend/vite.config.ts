import { readdirSync, rmSync, statSync } from 'node:fs'
import { join } from 'node:path'
import react, { reactCompilerPreset } from '@vitejs/plugin-react'
import babel from '@rolldown/plugin-babel'
import { defineConfig, type Plugin } from 'vite'

/**
 * Scene files (PLY, labels, structure) are served from private storage through the backend. The local copies under
 * public/assets/<scene>/ exist only so `npm run dev` works offline, and must never be bundled into a deployment
 * (hundreds of MB). Vite's own hashed bundles live in dist/assets as files, so only the folders are removed.
 */
function excludeLocalScenes(): Plugin {
  let outDir = 'dist'
  return {
    name: 'exclude-local-scenes',
    apply: 'build',
    configResolved(config) {
      outDir = config.build.outDir
    },
    closeBundle() {
      for (const parent of [join(outDir, 'assets'), join(outDir, 'data')]) {
        let entries: string[]
        try {
          entries = readdirSync(parent)
        } catch {
          continue // nothing was copied
        }
        for (const name of entries) {
          const path = join(parent, name)
          if (statSync(path).isDirectory()) rmSync(path, { recursive: true, force: true })
        }
      }
      rmSync(join(outDir, 'data'), { recursive: true, force: true })
    },
  }
}

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    react(),
    babel({ presets: [reactCompilerPreset()] }),
    excludeLocalScenes(),
  ],
  server: {
    // Local development: same-origin calls to the API and the health check reach the FastAPI backend.
    proxy: {
      '/api': 'http://127.0.0.1:8000',
      '/health': 'http://127.0.0.1:8000',
    },
  },
})