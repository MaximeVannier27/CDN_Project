FROM python:3.12-alpine
RUN apk add --no-cache iproute2
RUN pip install --no-cache-dir flask
WORKDIR /app
COPY app.py /app/app.py
CMD ["python3", "/app/app.py"]
