# syntax=docker/dockerfile:1
FROM node:22-bookworm-slim AS node

FROM python:3.12-slim-bookworm

# Node 22 for Vite (web/package.json engines: ^20.19.0 || >=22.12.0)
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && apt-get update \
 && apt-get install -y --no-install-recommends git \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Backend (no Python lockfile; install from pyproject.toml)
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir -e .

# Frontend dependencies from the lockfile
COPY web/package.json web/package-lock.json ./web/
RUN cd web && npm ci

COPY . .

# Disposable config: fresh data dir, API on loopback for the Vite proxy
RUN mkdir -p /etc/orch \
 && printf '%s\n' \
    'data_dir = "/data"' \
    'project_dir = "/app"' \
    'roles_dir = "/app/roles"' \
    'api_host = "127.0.0.1"' \
    'api_port = 8420' \
    > /etc/orch/config.toml

# The browser reaches this container through a random host port. Keep the
# browser's Host header on proxied API calls so the backend's same-origin
# check passes, and drop the plugin that controls the host's primary backend.
COPY <<'EOF' /etc/orch/vite.config.mjs
import original from '/app/web/vite.config.ts';
export default async (env) => {
  const config = await (typeof original === 'function' ? original(env) : original);
  const plugins = [config.plugins || []].flat(Infinity).filter(p => p && p.name !== 'local-backend-controls');
  const proxy = Object.fromEntries(Object.entries(config.server?.proxy || {})
    .map(([path, rule]) => [path, {...rule, changeOrigin: false}]));
  return {...config, plugins, root: '/app/web',
    server: {...config.server, host: '0.0.0.0', port: 5173, strictPort: true, proxy}};
};
EOF

EXPOSE 5173

CMD ["sh", "-c", "orch -c /etc/orch/config.toml start & exec node web/node_modules/vite/bin/vite.js --config /etc/orch/vite.config.mjs"]
