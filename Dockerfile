FROM python:3.13-slim
WORKDIR /studio
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py REVISION .
COPY static static
USER 1000:1000
CMD ["gunicorn","--no-control-socket","--threads","6","--bind","0.0.0.0:8096","--certfile","/tls/server.crt","--keyfile","/tls/server.key","app:app"]
