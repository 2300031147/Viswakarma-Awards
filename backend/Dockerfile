FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt
COPY . /app/backend/
ENV APEX_HOST=0.0.0.0 APEX_PORT=5050
EXPOSE 5050
CMD ["python", "-u", "backend/server.py"]
