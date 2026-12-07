FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data FASTEMBED_CACHE_PATH=/srv/models
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# embedding model of the local food DB baked into the image, so startup does not download it
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2')"
# Claude Code, for the "Claude (subscription)" models: only with INSTALL_CLAUDE_CODE=true in the .env file
ARG INSTALL_CLAUDE_CODE=false
ENV PATH=/root/.local/bin:$PATH
RUN if [ "$INSTALL_CLAUDE_CODE" = "true" ]; then       apt-get update && apt-get install -y --no-install-recommends curl ca-certificates       && curl -fsSL https://claude.ai/install.sh | bash && claude --version       && apt-get purge -y curl && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*;     fi
COPY app ./app
COPY web ./web
EXPOSE 8000
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/config')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
