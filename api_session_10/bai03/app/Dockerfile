FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py .
EXPOSE 5000
# 1 worker + nhiều thread: registry metrics nằm trong 1 process nên số liệu chính xác.
# (Nhiều worker cần chế độ multiprocess của prometheus_client - không cần cho bài này.)
CMD ["gunicorn", "-w", "1", "--threads", "16", "-b", "0.0.0.0:5000", "app:app"]
