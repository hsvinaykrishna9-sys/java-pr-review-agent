FROM python:3.12-slim

ARG PMD_VERSION=7.30.0
RUN apt-get update \
 && apt-get install -y --no-install-recommends default-jre-headless curl unzip git \
 && rm -rf /var/lib/apt/lists/* \
 && curl -fsSL -o /tmp/pmd.zip "https://github.com/pmd/pmd/releases/download/pmd_releases%2F${PMD_VERSION}/pmd-dist-${PMD_VERSION}-bin.zip" \
 && unzip -q /tmp/pmd.zip -d /opt \
 && ln -s /opt/pmd-bin-${PMD_VERSION}/bin/pmd /usr/local/bin/pmd \
 && rm /tmp/pmd.zip

WORKDIR /agent
RUN git config --system --add safe.directory "*"
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY reviewer ./reviewer
COPY rulesets ./rulesets
COPY entrypoint.sh .
RUN chmod +x entrypoint.sh
ENV PYTHONPATH=/agent PYTHONUNBUFFERED=1
ENTRYPOINT ["/agent/entrypoint.sh"]
