FROM python:3.12.16-slim-bookworm

RUN apt-get update \
    && apt-get install --yes --no-install-recommends bash dash util-linux \
    && rm -rf /var/lib/apt/lists/* \
    && if [ ! -e /usr/bin/python3 ]; then ln -s /usr/local/bin/python3 /usr/bin/python3; fi \
    && groupadd --gid 10001 tool-fixture \
    && useradd --uid 10001 --gid 10001 --create-home --shell /bin/sh tool-fixture \
    && install -d -m 0700 -o 10001 -g 10001 /var/tmp/tool-fixtures

ENV TMPDIR=/var/tmp/tool-fixtures \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    LC_ALL=C.UTF-8

WORKDIR /opt/tool
COPY --chown=0:0 . .
USER 10001:10001

ENTRYPOINT ["python3", "-I", "-B", "src/tool.py"]
CMD ["self-test", "--json"]
