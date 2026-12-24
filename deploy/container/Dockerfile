# Development only. Supply a reviewed Python 3.12 Alpine image by digest:
#   --build-arg BASE_IMAGE=docker.io/library/python:3.12-alpine@sha256:<digest>
# There is no default, so nothing is built on an unreviewed base by accident.
ARG BASE_IMAGE
FROM ${BASE_IMAGE} AS dependencies
COPY requirements-runtime.txt /build/requirements-runtime.txt
COPY wheelhouse/ /build/wheelhouse/
RUN --network=none python -m venv /opt/dav \
 && /opt/dav/bin/python -m pip install --no-index --no-cache-dir --require-hashes --find-links /build/wheelhouse -r /build/requirements-runtime.txt \
 && /opt/dav/bin/python -m pip check \
 && /opt/dav/bin/python -m pip uninstall -y pip

FROM ${BASE_IMAGE}
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# Take the security fixes that are newer than the base image, then remove the
# installers. The running server needs neither pip nor apk.
RUN apk upgrade --no-cache \
 && python -m pip uninstall -y pip \
 && rm -rf /usr/local/lib/python3.12/ensurepip /root/.cache \
 && apk del --no-cache apk-tools
COPY --from=dependencies /opt/dav /opt/dav
COPY --chmod=0444 radicale.conf /etc/goreecloud-dav/radicale.conf
RUN chmod 0755 /etc/goreecloud-dav && mkdir -p /var/lib/goreecloud-dav && chown 10001:10001 /var/lib/goreecloud-dav
USER 10001:10001
WORKDIR /var/lib/goreecloud-dav
ENTRYPOINT ["/opt/dav/bin/python", "-m", "radicale", "--config", "/etc/goreecloud-dav/radicale.conf"]
