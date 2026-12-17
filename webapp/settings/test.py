# flake8: noqa: F405, F403
import os

# Tests (webapp + data-platform) must not require django-debug-toolbar /
# django-browser-reload. If DEBUG=True comes from the environment, settings.base
# would register those apps before this module loads; force DEBUG off first.
os.environ["DEBUG"] = "false"

from settings.base import *

# Add test hosts to ALLOWED_HOSTS for integration tests
ALLOWED_HOSTS = ALLOWED_HOSTS + [
    "lvao.ademe.fr",
    "quefairedemesdechets.ademe.fr",
]

# Tests open the assistant's screens directly, outside any iframe.
ASSISTANT = {**ASSISTANT, "V2_STANDALONE_REDIRECT": False}

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.dummy.DummyCache",
    },
    "database": {
        "BACKEND": "django.core.cache.backends.dummy.DummyCache",
    },
}

# Run background tasks synchronously in tests so assertions see their effects.
# ENQUEUE_ON_COMMIT=False is required: pytest wraps each test in a transaction
# that never commits, so on-commit enqueueing would never fire.
TASKS = {
    "default": {
        "BACKEND": "django.tasks.backends.immediate.ImmediateBackend",
        "ENQUEUE_ON_COMMIT": False,
    }
}

STORAGES["default"]["BACKEND"] = "django.core.files.storage.InMemoryStorage"
STORAGES["staticfiles"] = {
    "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
}

MIDDLEWARE = [
    middleware
    for middleware in MIDDLEWARE
    if middleware
    not in [
        "whitenoise.middleware.WhiteNoiseMiddleware",
        "debug_toolbar.middleware.DebugToolbarMiddleware",
    ]
]

# The tests that check the second factor turn it on with the `settings`
# fixture; the others log in with force_login and skip it.
OTP_REQUIRED = False
WAGTAIL_2FA_REQUIRED = False

# A key for the OIDC provider tests, generated once per test run.
if not OAUTH2_PROVIDER["OIDC_RSA_PRIVATE_KEY"]:
    from jwcrypto.jwk import JWK

    OAUTH2_PROVIDER = {
        **OAUTH2_PROVIDER,
        "OIDC_ENABLED": True,
        "OIDC_RSA_PRIVATE_KEY": JWK.generate(kty="RSA", size=2048)
        .export_to_pem(private_key=True, password=None)
        .decode(),
    }
