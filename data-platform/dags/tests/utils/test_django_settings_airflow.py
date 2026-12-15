"""Airflow sets Django up with settings.airflow, the tests with settings.test.

settings.airflow narrows INSTALLED_APPS, so a setting of settings.base that
needs an app left out of it (WAGTAILIMAGES_IMAGE_MODEL for instance) breaks
every DAG task using Django, while the tests still pass: hence a setup in a
separate process with the Airflow settings.
"""

import os
import subprocess
import sys


def test_django_setup_with_airflow_settings():
    result = subprocess.run(
        [sys.executable, "-c", "import django; django.setup()"],
        env={
            **os.environ,
            "DJANGO_SETTINGS_MODULE": "settings.airflow",
            "PYTHONPATH": os.pathsep.join(sys.path),
        },
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
