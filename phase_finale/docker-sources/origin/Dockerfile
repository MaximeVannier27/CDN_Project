FROM python:3.12-alpine
RUN apk add --no-cache iproute2 curl ethtool
RUN pip install --no-cache-dir flask requests
WORKDIR /app
COPY app.py /opt/app-src/app.py
COPY start.sh /start.sh
COPY plan_adressage.csv /app/plan_adressage.csv
COPY data/ /opt/data-src/
COPY DB_update.py /opt/tools/DB_update.py
RUN printf '#!/bin/sh\nexec python3 /opt/tools/DB_update.py "$@"\n' > /usr/local/bin/DB_update \
    && chmod +x /usr/local/bin/DB_update /start.sh
