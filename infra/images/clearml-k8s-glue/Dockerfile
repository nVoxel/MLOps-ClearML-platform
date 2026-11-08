# ClearML Agent Kubernetes glue on a current Python.
#
# The upstream image (allegroai/clearml-agent-k8s-base) is from 2022 and runs
# Python 3.6, which can only run clearml-agent <= 1.9.3; that agent cannot
# re-queue tasks on ClearML Server 2.x. This image ships clearml-agent 3.x and
# the matching glue launcher, and is a drop-in for the clearml-agent Helm chart.
FROM python:3.11-slim-bookworm

ARG CLEARML_AGENT_VERSION=3.0.3
ARG GLUE_LAUNCHER_SHA256=7100d4ee0a67bccb72663771eddab83f3029c92137b39f3f02d4d9af6e77e80e
ARG KUBECTL_VERSION=v1.37.2
ARG KUBECTL_SHA256=c04487523e7aa7d1493f7808174c899db93d7a9cf57531420cd76b9bd415f8f4

RUN apt-get update \
    && apt-get install -y --no-install-recommends bash ca-certificates curl git \
    && rm -rf /var/lib/apt/lists/*

RUN curl -fsSLo /usr/local/bin/kubectl \
        "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/amd64/kubectl" \
    && echo "${KUBECTL_SHA256}  /usr/local/bin/kubectl" | sha256sum -c - \
    && chmod 755 /usr/local/bin/kubectl

RUN pip install --no-cache-dir "clearml-agent==${CLEARML_AGENT_VERSION}"

WORKDIR /root
RUN curl -fsSLo /root/k8s_glue_example.py \
        "https://raw.githubusercontent.com/clearml/clearml-agent/v${CLEARML_AGENT_VERSION}/examples/k8s_glue_example.py" \
    && echo "${GLUE_LAUNCHER_SHA256}  /root/k8s_glue_example.py" | sha256sum -c - \
    && touch /root/.bashrc

COPY entrypoint.sh /root/entrypoint.sh
RUN chmod 755 /root/entrypoint.sh

ENTRYPOINT ["/root/entrypoint.sh"]
