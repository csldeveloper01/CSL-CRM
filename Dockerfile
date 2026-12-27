FROM node:22-alpine AS web
WORKDIR /w
COPY frontend .
RUN npm install && npm run build
FROM python:3.12-slim
WORKDIR /app
COPY backend .
RUN pip install --no-cache-dir -r requirements.txt
COPY --from=web /w/dist static
CMD ["uvicorn","main:app","--host","0.0.0.0","--port","8000"]
