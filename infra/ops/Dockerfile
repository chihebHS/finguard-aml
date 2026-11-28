# Operator toolbox: FinGuard CLI + Azure CLI + Terraform in one Linux container.
# Useful on workstations where an antivirus inspects HTTPS on the host: the Docker VM's
# traffic is not intercepted, so these tools see genuine certificates.
#   docker build -t finguard-ops -f infra/ops/Dockerfile .
#   docker run -it --rm -v ${PWD}:/work -v ${PWD}/src:/app/src -v finguard-azure:/root/.azure finguard-ops
ARG BASE=ghcr.io/chihebhs/finguard-aml:latest
FROM ${BASE}

USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl gnupg lsb-release unzip \
    && curl -sL https://aka.ms/InstallAzureCLIDeb | bash \
    && rm -rf /var/lib/apt/lists/*

ARG TF_VERSION=1.9.8
RUN curl -fsSL -o /tmp/terraform.zip \
      "https://releases.hashicorp.com/terraform/${TF_VERSION}/terraform_${TF_VERSION}_linux_amd64.zip" \
    && unzip -q /tmp/terraform.zip -d /usr/local/bin \
    && rm /tmp/terraform.zip

WORKDIR /work
ENTRYPOINT []
CMD ["bash"]
