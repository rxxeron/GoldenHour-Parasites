FROM node:24-alpine AS portal
WORKDIR /portal
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend ./
RUN npm run build && node -e "\
  const fs = require('fs'), path = require('path'), zlib = require('zlib'); \
  const exts = new Set(['.js', '.css', '.html', '.svg', '.json']); \
  const walk = (d) => { \
    for (const e of fs.readdirSync(d, { withFileTypes: true })) { \
      const p = path.join(d, e.name); \
      if (e.isDirectory()) walk(p); \
      else if (exts.has(path.extname(e.name))) { \
        const b = fs.readFileSync(p); \
        fs.writeFileSync(p + '.gz', zlib.gzipSync(b, { level: 9 })); \
        fs.writeFileSync(p + '.br', zlib.brotliCompressSync(b)); \
      } \
    } \
  }; \
  walk('dist');"

FROM caddy:2-alpine
COPY deploy/Caddyfile /etc/caddy/Caddyfile
COPY --from=portal /portal/dist /srv/portal
