"""Assemble a standalone Vue project from a validated PageSpec and synthetic records."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from engine.page_spec import normalize_page_spec

from .vue_generator import render_vue_page


def _typescript_mock(spec: dict[str, Any], data_file: str) -> str:
    mock_spec = {key: value for key, value in spec.items() if key != "presentation"}
    serialized_spec = json.dumps(mock_spec, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return f'''import {{ defineConfig, type Plugin }} from 'vite'
import vue from '@vitejs/plugin-vue'
import records from './{data_file}' with {{ type: 'json' }}

const pageSpec = {serialized_spec} as const

function valueAt(value: unknown, path: string): unknown {{
  return path.split('.').reduce<unknown>((current, segment) => {{
    if (typeof current !== 'object' || current === null) return undefined
    return (current as Record<string, unknown>)[segment]
  }}, value)
}}

function setAt(target: Record<string, unknown>, path: string, value: unknown): void {{
  const segments = path.split('.')
  let current = target
  for (const segment of segments.slice(0, -1)) {{
    const next = current[segment]
    if (typeof next !== 'object' || next === null) current[segment] = {{}}
    current = current[segment] as Record<string, unknown>
  }}
  current[segments.at(-1)!] = value
}}

function mockApi(): Plugin {{
  return {{ name: 'contract-synthetic-api-mock', configureServer(server) {{
    server.middlewares.use((request, response, next) => {{
      const httpRequest = request as typeof request & {{ method?: string; url?: string }}
      if (httpRequest.method !== 'GET') return next()
      const url = new URL(httpRequest.url ?? '/', 'http://localhost')
      response.setHeader('Content-Type', 'application/json; charset=utf-8')
      if (url.pathname === pageSpec.api.listPath) {{
        const matched = records.filter((record) => pageSpec.filters.every((filter) => {{
          const requested = url.searchParams.get(filter.parameter) ?? ''
          if (!requested) return true
          const actual = String(valueAt(record, pageSpec.bindings[filter.field as keyof typeof pageSpec.bindings]) ?? '')
          return filter.control === 'select'
            ? actual === requested
            : actual.toLocaleLowerCase().includes(requested.toLocaleLowerCase())
        }}))
        const page = Math.max(1, Number(url.searchParams.get(pageSpec.pagination.pageParameter)) || 1)
        const size = Math.max(1, Number(url.searchParams.get(pageSpec.pagination.sizeParameter)) || 10)
        const payload: Record<string, unknown> = {{}}
        setAt(payload, pageSpec.pagination.recordsPath, matched.slice((page - 1) * size, page * size))
        setAt(payload, pageSpec.pagination.totalPath, matched.length)
        setAt(payload, pageSpec.pagination.pageParameter, page)
        setAt(payload, pageSpec.pagination.sizeParameter, size)
        response.end(JSON.stringify(payload))
        return
      }}
      const detailPath = pageSpec.api.detailPath
      const idMarker = detailPath.indexOf('{{id}}')
      const detailPrefix = detailPath.slice(0, idMarker)
      const detailSuffix = detailPath.slice(idMarker + '{{id}}'.length)
      const matchesDetail = url.pathname.startsWith(detailPrefix) && url.pathname.endsWith(detailSuffix)
      const encodedId = matchesDetail
        ? url.pathname.slice(detailPrefix.length, url.pathname.length - detailSuffix.length || undefined)
        : ''
      if (encodedId && !encodedId.includes('/')) {{
        const idPath = pageSpec.bindings.id
        const record = records.find((item) => String(valueAt(item, idPath)) === decodeURIComponent(encodedId))
        response.statusCode = record ? 200 : 404
        response.end(JSON.stringify(record ?? {{ message: 'Synthetic record not found' }}))
        return
      }}
      next()
    }})
  }} }}
}}

export default defineConfig({{ plugins: [vue(), mockApi()] }})
'''


def render_vue_project_files(
    spec: dict[str, Any], *, data_file: str | None = None
) -> dict[str, str]:
    """Return a standalone Vue project whose local Mock follows the PageSpec."""
    spec = normalize_page_spec(spec)
    page = spec["page"]
    data_file = data_file or f"{spec['pageId']}.json"
    app_source = render_vue_page(spec)
    title = page["title"]
    page_id = spec["pageId"]
    return {
        "README.md": (
            f"# {title}预览\n\n需要 Node.js 24。运行 `npm ci`、`npm run typecheck`、`npm run build`，"
            f"再用 `npm run dev -- --host 127.0.0.1` 预览。合成数据位于 `{data_file}`，Mock 可独立运行。\n"
        ),
        "index.html": (
            "<!doctype html>\n<html lang=\"zh-CN\">\n  <head>\n"
            "    <meta charset=\"UTF-8\" />\n"
            "    <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\" />\n"
            "    <link rel=\"icon\" href=\"data:,\" />\n"
            f"    <title>{html.escape(title, quote=False)}</title>\n"
            "  </head>\n  <body>\n    <div id=\"app\"></div>\n"
            "    <script type=\"module\" src=\"/src/main.ts\"></script>\n"
            "  </body>\n</html>\n"
        ),
        "package.json": (
            "{\n"
            f'  "name": "frontcraft-{page_id}-page",\n'
            '  "private": true,\n'
            '  "version": "0.1.0",\n'
            '  "type": "module",\n'
            '  "scripts": { "dev": "vite", "typecheck": "vue-tsc --noEmit", "build": "npm run typecheck && vite build" },\n'
            '  "dependencies": { "vue": "3.5.47" },\n'
            '  "devDependencies": { "@vitejs/plugin-vue": "6.1.1", "typescript": "5.9.3", "vite": "8.4.4", "vue-tsc": "3.4.3" }\n'
            "}\n"
        ),
        "tsconfig.json": (
            "{\n"
            '  "compilerOptions": {\n'
            '    "target": "ES2022", "useDefineForClassFields": true, "module": "ESNext",\n'
            '    "lib": ["ES2022", "DOM", "DOM.Iterable"], "skipLibCheck": true,\n'
            '    "moduleResolution": "Bundler", "allowImportingTsExtensions": true,\n'
            '    "resolveJsonModule": true, "isolatedModules": true, "verbatimModuleSyntax": true,\n'
            '    "noEmit": true, "strict": true\n'
            '  },\n'
            '  "include": ["src/**/*.ts", "src/**/*.vue", "vite.config.ts"]\n'
            "}\n"
        ),
        "vite.config.ts": _typescript_mock(spec, data_file),
        "src/main.ts": "import { createApp } from 'vue'\nimport App from './App.vue'\n\ncreateApp(App).mount('#app')\n",
        "src/App.vue": app_source,
        data_file: "[]\n",
        "src/env.d.ts": "/// <reference types=\"vite/client\" />\n",
    }


def write_vue_project(
    spec: dict[str, Any], destination: str | Path, *, data_file: str | None = None
) -> list[Path]:
    """Write a standalone Vue app, creating only files owned by this generator."""
    root = Path(destination)
    written = []
    for relative_path, content in render_vue_project_files(spec, data_file=data_file).items():
        target = root / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
        written.append(target)
    return written
