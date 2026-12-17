# Metabase behind oauth2-proxy, with the Django webapp as OIDC provider, in one
# container.
#
# Metabase OSS has no OIDC: oauth2-proxy listens on the container port and
# proxies to Metabase, which only listens on 127.0.0.1. Built from the metabase/
# directory. See docs/how-to/infrastructure/metabase-oidc-gate.md.
#
# Upgrading Metabase: bump METABASE_VERSION (and its digest) and rebuild.
ARG METABASE_VERSION=v0.64.7.x
ARG METABASE_DIGEST=sha256:43397368798f2e74a8568005c0452c33d8b0c5e3426ba1a80a20fcb3d4dce43d
ARG OAUTH2_PROXY_VERSION=v7.15.6
ARG OAUTH2_PROXY_DIGEST=sha256:c3415e8660af553f5e18f5d90db050614c02493c0ac6260ac59442f6d9b12048

# Only the static binary is taken from the official image
FROM quay.io/oauth2-proxy/oauth2-proxy:${OAUTH2_PROXY_VERSION}@${OAUTH2_PROXY_DIGEST} AS oauth2-proxy

FROM metabase/metabase:${METABASE_VERSION}@${METABASE_DIGEST}

COPY --from=oauth2-proxy /bin/oauth2-proxy /usr/local/bin/oauth2-proxy
COPY --chmod=0755 entrypoint.sh /app/oidc-gate-entrypoint.sh

# oauth2-proxy. Metabase listens on 127.0.0.1:3000, unreachable from outside.
EXPOSE 8080

# The entrypoint of the base image (/app/run_metabase.sh) is started by ours
ENTRYPOINT ["/app/oidc-gate-entrypoint.sh"]
