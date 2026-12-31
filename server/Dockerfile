# 파이썬 판과 이미지 내용을 모두 못박는다. 태그가 바뀌어도 같은 이미지를 받는다.
FROM python:3.13.18-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7
WORKDIR /app
# 회사망이 인증서를 바꿔 끼우면 certs/company-ca.pem 에 회사 인증서를 둔다. 없으면 그냥 지나간다
COPY requirements.txt cert[s]/company-ca.pem ./
RUN if [ -s company-ca.pem ]; then export PIP_CERT=/app/company-ca.pem; fi; pip install --no-cache-dir --no-compile --require-hashes -r requirements.txt
COPY history_server ./history_server
RUN useradd --uid 10001 --no-create-home app && install -d -o app -g app -m 700 /data
USER app
ENV TK_DATA=/data TK_HOST=0.0.0.0 TK_PORT=8080 PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=6s --start-period=10s CMD ["python", "-m", "history_server", "health"]
ENTRYPOINT ["python", "-m", "history_server"]
CMD ["serve"]
