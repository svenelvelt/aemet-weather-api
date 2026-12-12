# Build stage: install the locked dependencies and build the static page.
FROM node:26-alpine AS build
WORKDIR /app

# Dependencies first, in their own layer, so a code change doesn't reinstall them.
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY . .
RUN npm run build


# Runtime stage: nginx serves the page and passes /api to the API, so the
# browser sees one origin and no CORS is needed. Runs as a non-root user.
FROM nginxinc/nginx-unprivileged:1.31-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
