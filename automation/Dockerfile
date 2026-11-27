# Debian 13 (trixie) ships OpenSSL 3.5, which is required for the hybrid ML-KEM TLS
# groups (see crypto_setup/openssl-smile.cnf) and glibc, so scikit-learn and friends
# install from prebuilt wheels.
FROM debian:13-slim

ARG PASSWORD=password

# openssh    - SSH server for Ansible to connect to
# bash       - required by Ansible and startup scripts
# python3    - required by Ansible modules
# py3-pip    - required to install Python dependencies
# rsync      - required by ansible.posix.synchronize for repo transfer
# git        - optional but useful on target machines
RUN export DEBIAN_FRONTEND=noninteractive \
  && apt-get update \
  && apt-get install -y --no-install-recommends \
       openssh-server bash python3 python3-pip rsync git ca-certificates \
       build-essential cmake ninja-build libssl-dev \
  && sed -i 's/#\?PermitRootLogin.*/PermitRootLogin yes/' /etc/ssh/sshd_config \
  && echo "root:${PASSWORD}" | chpasswd \
  && mkdir -p /run/sshd \
  && apt-get clean \
  && rm -rf /var/lib/apt/lists/*

# Build liboqs once into the image (liboqs-python compiles it on first import and
# looks it up again from ~/_oqs when installed into the deployment venv).
RUN pip3 install --no-cache-dir --break-system-packages liboqs-python==0.16.0.1 \
  && python3 -c "import oqs; print('liboqs', oqs.oqs_version())"

RUN sed -ie 's/#Port 22/Port 22/g' /etc/ssh/sshd_config
RUN /usr/bin/ssh-keygen -A
RUN ssh-keygen -t rsa -b 4096 -f /etc/ssh/ssh_host_key

ENV NOTVISIBLE "in users profile"
RUN echo "export VISIBLE=now" >> /etc/profile

EXPOSE 22
CMD ["/usr/sbin/sshd", "-D"]
