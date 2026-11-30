FROM alpine:latest
RUN apk add --no-cache curl iproute2 python3 ethtool
COPY start.sh /start.sh
COPY plan_adressage.csv /app/plan_adressage.csv
RUN chmod +x /start.sh