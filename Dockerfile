FROM node:22-bookworm-slim AS ui
WORKDIR /ui
COPY callguard-sentinel/package*.json ./
RUN npm ci --legacy-peer-deps --no-audit --no-fund
COPY callguard-sentinel/ ./
RUN npx --no-install tsc -p tsconfig.app.json && npm run build

FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/* && useradd --create-home sentinel && install -d -o sentinel -g sentinel /home/sentinel/.cache
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY sentinel/ ./sentinel/
COPY --from=ui /ui/dist ./callguard-sentinel/dist
USER sentinel
ENV OMP_NUM_THREADS=1
EXPOSE 8000
CMD ["python","-m","uvicorn","sentinel.server:app","--host","0.0.0.0","--port","8000","--ws-max-size","100000"]
