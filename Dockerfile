# docker build -t saig . && docker run -p 8001:8001 saig 01
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 fonts-wqy-zenhei && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu -r requirements.txt
COPY . .
RUN python tools/check_models.py
ENV SAIG_HOST=0.0.0.0
ENTRYPOINT ["python", "run.py"]
CMD ["01"]
