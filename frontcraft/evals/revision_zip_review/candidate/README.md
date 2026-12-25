# 校准记录 · 独立预览

在解包后的项目目录执行以下命令。需要 Node.js、npm 和已填充本机平台所需依赖的离线 npm 缓存。不需要工作台、后端或模型。若缓存不是 npm 默认缓存，请先设置 `npm_config_cache` 指向已有缓存。

```powershell
npm ci --offline --ignore-scripts --no-audit --no-fund
npm run typecheck
npm run build
node ./node_modules/vite/bin/vite.js preview --host 127.0.0.1 --port 4173 --strictPort
```

浏览器打开 `http://127.0.0.1:4173/`，查看页头并点击左侧 `cal-01` 查看详情。端口被占用时同时调整命令和地址；结束时按 Ctrl+C 关闭预览。
