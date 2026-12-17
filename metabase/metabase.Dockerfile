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

# oauth2-proxy settings that do not depend on the environment. The others are
# listed in entrypoint.sh.
ENV OAUTH2_PROXY_HTTP_ADDRESS=0.0.0.0:8080 \
    OAUTH2_PROXY_UPSTREAMS=http://127.0.0.1:3000/ \
    # The nginx gateway waits 300 s for Metabase: long queries must not be cut
    # sooner by the proxy (30 s by default)
    OAUTH2_PROXY_UPSTREAM_TIMEOUT=300s \
    # Behind the nginx gateway, which sets X-Forwarded-*
    OAUTH2_PROXY_REVERSE_PROXY=true \
    OAUTH2_PROXY_PROVIDER=oidc \
    OAUTH2_PROXY_SKIP_PROVIDER_BUTTON=true \
    OAUTH2_PROXY_SCOPE="openid email profile groups" \
    # Authorization by Django group (OAUTH2_PROXY_ALLOWED_GROUPS), not by email
    OAUTH2_PROXY_OIDC_GROUPS_CLAIM=groups \
    OAUTH2_PROXY_EMAIL_DOMAINS=* \
    # oauth2-proxy sends no nonce by default
    OAUTH2_PROXY_INSECURE_OIDC_SKIP_NONCE=false \
    OAUTH2_PROXY_CODE_CHALLENGE_METHOD=S256 \
    OAUTH2_PROXY_COOKIE_SECURE=true \
    OAUTH2_PROXY_COOKIE_SAMESITE=lax \
    # Every 5 minutes the session is refreshed at Django with the refresh
    # token: the groups are read again, so removing someone from the group, or
    # deactivating them, takes effect within 5 minutes. 12 hours at most, then
    # a new login at Django.
    OAUTH2_PROXY_COOKIE_REFRESH=5m \
    OAUTH2_PROXY_COOKIE_EXPIRE=12h \
    # Scaleway probes, which reach Metabase through the proxy
    OAUTH2_PROXY_SKIP_AUTH_ROUTES="GET=^/api/health$" \
    # The Metabase frontend gets a 401 rather than a redirect to Django
    OAUTH2_PROXY_API_ROUTES=^/api/ \
    OAUTH2_PROXY_SILENCE_PING_LOGGING=true

# oauth2-proxy. Metabase listens on 127.0.0.1:3000, unreachable from outside.
EXPOSE 8080

# The entrypoint of the base image (/app/run_metabase.sh) is started by ours
ENTRYPOINT ["/app/oidc-gate-entrypoint.sh"]
