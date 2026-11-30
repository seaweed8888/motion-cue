FROM python:3.13-slim
WORKDIR /app
RUN pip install --no-cache-dir paho-mqtt==2.1.0
COPY monitoring /app/monitoring
USER 10001
EXPOSE 8765
ENTRYPOINT ["python", "-m", "monitoring.app"]
CMD ["--config", "/config/config.json"]
