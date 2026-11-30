FROM node:24-alpine AS build
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./frontend/
RUN ONNXRUNTIME_NODE_INSTALL_CUDA=skip npm --prefix frontend ci
COPY frontend/index.html frontend/tsconfig.json frontend/vite.config.mjs frontend/local-speech.mjs ./frontend/
COPY frontend/src ./frontend/src
COPY demo_assets/hinglish.wav ./demo_assets/hinglish.wav
RUN VITE_CALLSAATHI_HOSTED_SPEECH=1 npm --prefix frontend run build

FROM nginx:alpine
COPY frontend/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/frontend/dist /usr/share/nginx/html
EXPOSE 8080
