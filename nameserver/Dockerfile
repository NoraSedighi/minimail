# build context = repo root:  docker build -f nameserver/Dockerfile .
FROM python:3.12-slim
WORKDIR /app
COPY shared/ /app/shared/
COPY nameserver/ /app/nameserver/
COPY zones.txt /app/zones.txt
ENV PYTHONPATH=/app ZONES_FILE=/app/zones.txt DNS_PORT=53
EXPOSE 53/udp
CMD ["python", "-u", "-m", "nameserver.server"]
