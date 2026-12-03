FROM python:3.12-alpine
RUN apk add --no-cache curl iproute2 frr ethtool
RUN pip install --no-cache-dir flask requests
WORKDIR /app
COPY app.py /opt/app-src/app.py
COPY disk_cache.py lfu_core.py peers.py /opt/app-src/
COPY start.sh /start.sh
COPY plan_adressage.csv /app/plan_adressage.csv
COPY data/ /opt/data-src/
RUN chmod +x /start.sh