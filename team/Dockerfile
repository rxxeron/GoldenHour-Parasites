FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /bin/uv
WORKDIR /srv
RUN uv pip install --system --no-cache asyncpg==0.32.0 fastapi==0.170.9 uvicorn==0.58.0 geoip2fast==1.2.2
COPY *.py page.html page.js ./
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "9100", "--no-access-log"]
