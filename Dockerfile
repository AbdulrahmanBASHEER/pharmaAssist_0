# The PharmaAssistant server for a host such as Render (render.yaml, docs/hosting.md).
# The catalogue is built here once, so the server only copies it into its empty database at the first start.
FROM python:3.12-slim-trixie AS base
ENV PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv
COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt

FROM base AS seed
RUN apt-get update && apt-get install -y --no-install-recommends postgresql
COPY . .
RUN bash deploy/build_seed.sh /seed.sql.gz

FROM base
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client && rm -rf /var/lib/apt/lists/*
COPY backend/app backend/app
COPY backend/models/pack_names.json backend/models/pack_names.json
COPY database database
COPY data/palestine data/palestine
COPY data/israel data/israel
COPY data/ordinary_words data/ordinary_words
COPY deploy/start.sh deploy/start.sh
COPY --from=seed /seed.sql.gz /srv/seed.sql.gz
RUN python -m compileall -q backend/app && useradd --system pharma
USER pharma
EXPOSE 10000
CMD ["sh", "deploy/start.sh"]
