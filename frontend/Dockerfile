# Frontend image: build the static bundle, then serve it with nginx.
#
# The runtime stage carries no Node at all. A React app compiles to
# static files, so shipping the toolchain that produced them would be
# pure attack surface.
FROM node:24-alpine AS builder

WORKDIR /build

# Dependencies first, so a source-only change does not reinstall them.
COPY package.json package-lock.json ./
RUN npm ci

COPY . .

# Baked in at build time, because Vite substitutes VITE_* variables into
# the bundle — there is no runtime environment in a browser to read them
# from. A different API URL means a different build.
ARG VITE_API_URL=http://localhost:8000
ENV VITE_API_URL=$VITE_API_URL

RUN npm run build


FROM nginx:1.27-alpine AS runtime

COPY --from=builder /build/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD wget -q --spider http://localhost/ || exit 1
