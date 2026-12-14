FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends ethtool iproute2 tcpdump \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY mailserver/ /app/mailserver/
COPY shared/ /app/shared/
ENV PYTHONPATH=/app MAIL_HOST=0.0.0.0 MAIL_PORT=2525
EXPOSE 2525/tcp
CMD ["python", "-u", "-m", "mailserver.main"]
