"""Minimal PostHog API client (insights + query), with retries"""

import logging
import time
from typing import Any

import requests

logger = logging.getLogger(__name__)

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class PostHogError(Exception):
    pass


class PostHogClient:
    def __init__(
        self,
        base_url: str,
        project_id: int | str,
        api_key: str,
        *,
        timeout: int = 120,
        max_retries: int = 4,
        backoff_seconds: float = 5.0,
        session: requests.Session | None = None,
    ):
        self.project_url = f"{base_url.rstrip('/')}/api/projects/{project_id}"
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds
        self.session = session or requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {api_key}"})

    @classmethod
    def from_django_settings(cls) -> "PostHogClient":
        from utils.django import django_setup_full

        django_setup_full()

        from django.conf import settings

        stats = settings.STATS
        return cls(
            base_url=stats["POSTHOG_BASE_URL"],
            project_id=stats["POSTHOG_PROJECT_ID"],
            api_key=stats["POSTHOG_PERSONAL_API_KEY"],
        )

    def _request(self, method: str, url: str, **kwargs) -> dict[str, Any]:
        for attempt in range(self.max_retries + 1):
            try:
                response = self.session.request(
                    method, url, timeout=self.timeout, **kwargs
                )
            except (requests.ConnectionError, requests.Timeout) as exc:
                if attempt == self.max_retries:
                    raise PostHogError(f"{method} {url} : {exc}") from exc
                self._sleep(attempt, None, str(exc))
                continue

            if response.status_code in RETRYABLE_STATUS_CODES:
                if attempt == self.max_retries:
                    raise PostHogError(
                        f"{method} {url} : HTTP {response.status_code} "
                        f"{response.text[:500]}"
                    )
                self._sleep(
                    attempt,
                    response.headers.get("Retry-After"),
                    f"HTTP {response.status_code}",
                )
                continue

            if not response.ok:
                raise PostHogError(
                    f"{method} {url} : HTTP {response.status_code} "
                    f"{response.text[:500]}"
                )
            return response.json()
        raise PostHogError(f"{method} {url} : nombre de tentatives épuisé")

    def _sleep(self, attempt: int, retry_after: str | None, reason: str) -> None:
        delay = self.backoff_seconds * 2**attempt
        if retry_after and retry_after.isdigit():
            delay = max(delay, int(retry_after))
        logger.warning(
            "PostHog : %s, nouvelle tentative dans %ss (%s/%s)",
            reason,
            delay,
            attempt + 1,
            self.max_retries,
        )
        time.sleep(delay)

    def list_insights(self, page_size: int = 100) -> list[dict]:
        """All saved insights (paginated)"""
        insights: list[dict] = []
        url: str | None = f"{self.project_url}/insights/"
        params: dict | None = {"saved": "true", "limit": page_size}
        while url:
            body = self._request("GET", url, params=params)
            insights.extend(body.get("results") or [])
            url = body.get("next")
            params = None  # "next" already carries the parameters
        return insights

    def query(self, query: dict) -> dict[str, Any]:
        """Synchronous execution of a query, ignoring the PostHog cache"""
        body = self._request(
            "POST",
            f"{self.project_url}/query/",
            json={"query": query, "refresh": "force_blocking"},
        )
        if body.get("error"):
            raise PostHogError(f"Erreur de query PostHog : {body['error']}")
        return body
