FROM python:3.11-slim
WORKDIR /relay
RUN mkdir /data
COPY src /relay/src
ENV PYTHONPATH=/relay/src PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
EXPOSE 24840
CMD ["python3", "-m", "orbitrelay", "--db", "/data/contacts.sqlite", "serve", "--host", "0.0.0.0", "--port", "24840"]
