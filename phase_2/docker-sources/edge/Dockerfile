FROM python:3.12-alpine
RUN apk add --no-cache curl iproute2
RUN pip install --no-cache-dir flask requests
WORKDIR /app
COPY app_scenario.py /opt/app-src/app.py
COPY disk_cache.py lfu_core.py /opt/app-src/
COPY start.sh /start.sh
COPY data/ /opt/data-src/
RUN chmod +x /start.sh
