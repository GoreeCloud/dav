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
COPY --chmod=a+rX,go-w services/ /opt/dav/app/services/
# Settings, data and the socket file come from outside.
RUN mkdir -p /etc/goreecloud-dav /var/lib/goreecloud-dav /run/goreecloud-dav \
 && chown 10001:10001 /etc/goreecloud-dav /var/lib/goreecloud-dav /run/goreecloud-dav
USER 10001:10001
WORKDIR /opt/dav/app
# Without settings it does not start. There are none in the image.
ENTRYPOINT ["/opt/dav/bin/python", "-m", "services.dav_policy.server"]
CMD ["/etc/goreecloud-dav/dav.toml"]
