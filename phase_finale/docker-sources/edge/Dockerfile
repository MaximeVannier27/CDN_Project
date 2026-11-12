FROM python:3.12-alpine
RUN apk add --no-cache curl iproute2 frr
RUN pip install --no-cache-dir flask
WORKDIR /app
COPY app.py /opt/app-src/app.py
COPY start.sh /start.sh
COPY plan_adressage.csv /app/plan_adressage.csv
COPY data/ /opt/data-src/
RUN chmod +x /start.sh