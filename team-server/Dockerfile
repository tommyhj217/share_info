# 파이썬 판과 이미지 내용을 모두 못박는다. 태그가 바뀌어도 같은 이미지를 받는다.
FROM python:3.13.18-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir --no-compile --require-hashes -r requirements.txt
COPY team_knowledge ./team_knowledge
RUN useradd --uid 10001 --no-create-home app && install -d -o app -g app -m 700 /data
USER app
ENV TK_DATA=/data TK_HOST=0.0.0.0 TK_PORT=8080 PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s CMD ["python", "-c", "import urllib.request as u; u.build_opener(u.ProxyHandler({})).open('http://127.0.0.1:8080/healthz', timeout=4)"]
ENTRYPOINT ["python", "-m", "team_knowledge"]
CMD ["serve"]
