FROM python:3.12-slim
WORKDIR /app
COPY app.py index.html ./
ENV HOST=0.0.0.0
ENV PORT=8000
ENV DB=/data/masar.db
ENV UPLOAD_DIR=/data/uploads
EXPOSE 8000
CMD ["python", "app.py"]
