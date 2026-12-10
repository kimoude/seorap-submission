FROM node:22-bookworm-slim AS assets
WORKDIR /assets
RUN npm install --no-audit --no-fund --ignore-scripts three@0.170.0

FROM python:3.13-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends poppler-utils tesseract-ocr tesseract-ocr-eng tesseract-ocr-kor tzdata xsltproc fonts-nanum && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY library/ library/
COPY web/ web/
COPY run.py requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY --from=assets /assets/node_modules/three/build/three.module.js web/vendor/three/build/three.module.js
COPY --from=assets /assets/node_modules/three/examples/jsm/controls/OrbitControls.js web/vendor/three/examples/jsm/controls/OrbitControls.js
COPY --from=assets /assets/node_modules/three/LICENSE web/vendor/three/LICENSE
ENV LIBRARY_BIND=0.0.0.0 LIBRARY_DATA=/data PYTHONDONTWRITEBYTECODE=1
EXPOSE 8765
CMD ["python", "run.py"]

