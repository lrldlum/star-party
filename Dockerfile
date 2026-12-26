FROM python:3.12-bookworm

RUN apt-get update && apt-get install -y --no-install-recommends \
        astrometry.net \
        libcfitsio10 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /srv
COPY backend/requirements.txt /srv/backend/requirements.txt
RUN pip install --no-cache-dir -r /srv/backend/requirements.txt
COPY backend /srv/backend
COPY docs /srv/docs
# backend/app imports host.core.* (engine_routes.py, party_routes.py, security.py ...): ship the host package too.
COPY host /srv/host
ENV PYTHONPATH=/srv/backend:/srv \
    DATA_DIR=/data \
    PYTHONUNBUFFERED=1 \
    FORWARDED_ALLOW_IPS=""
EXPOSE 8741
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8741", "--no-proxy-headers"]
