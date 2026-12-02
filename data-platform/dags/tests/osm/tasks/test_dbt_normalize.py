"""Tests for the OSM DBT normalization task wrapper (skip / run logic)."""

from unittest.mock import MagicMock, patch

import pytest
from airflow.sdk.exceptions import AirflowSkipException
from osm.tasks.dbt_normalize import (
    OSM_DBT_SELECT,
    OSM_RUN_ACTION,
    OSM_TEST_ACTION,
    PARAM_DBT_RUN_COMMAND,
    PARAM_DBT_TEST_COMMAND,
    PARAM_RUN_DBT,
    _osm_dbt_wrapper,
    osm_dbt_params,
)

RUN_COMMAND = f"dbt run --select {OSM_DBT_SELECT}"
TEST_COMMAND = f"dbt test --select {OSM_DBT_SELECT}"


@pytest.fixture
def ti():
    task_instance = MagicMock()
    task_instance.get_template_context.return_value = {}
    return task_instance


@pytest.fixture
def params():
    return {
        PARAM_RUN_DBT: True,
        PARAM_DBT_RUN_COMMAND: RUN_COMMAND,
        PARAM_DBT_TEST_COMMAND: TEST_COMMAND,
        "dry_run": False,
    }


class TestOsmDbtParams:

    def test_builds_default_selectors(self):
        built = osm_dbt_params()
        assert built[PARAM_DBT_RUN_COMMAND].value == RUN_COMMAND
        assert built[PARAM_DBT_TEST_COMMAND].value == TEST_COMMAND
        assert built[PARAM_RUN_DBT].value is True


class TestOsmDbtWrapper:

    def test_skip_when_command_missing(self, ti, params):
        params[PARAM_DBT_RUN_COMMAND] = ""
        with patch("osm.tasks.dbt_normalize.BashOperator") as mock_bash:
            with pytest.raises(AirflowSkipException):
                _osm_dbt_wrapper(OSM_RUN_ACTION, ti=ti, params=params)
            mock_bash.assert_not_called()

    def test_skip_when_run_dbt_is_false(self, ti, params):
        params[PARAM_RUN_DBT] = False
        with patch("osm.tasks.dbt_normalize.BashOperator") as mock_bash:
            with pytest.raises(AirflowSkipException):
                _osm_dbt_wrapper(OSM_RUN_ACTION, ti=ti, params=params)
            mock_bash.assert_not_called()

    def test_skip_when_dry_run(self, ti, params):
        params["dry_run"] = True
        with patch("osm.tasks.dbt_normalize.BashOperator") as mock_bash:
            with pytest.raises(AirflowSkipException):
                _osm_dbt_wrapper(OSM_RUN_ACTION, ti=ti, params=params)
            mock_bash.assert_not_called()

    def test_run_uses_dbt_run_command_param(self, ti, params):
        with patch("osm.tasks.dbt_normalize.BashOperator") as mock_bash:
            _osm_dbt_wrapper(OSM_RUN_ACTION, ti=ti, params=params)
            _, kwargs = mock_bash.call_args
            assert kwargs["bash_command"] == RUN_COMMAND
            mock_bash.return_value.execute.assert_called_once_with(context={})

    def test_test_uses_dbt_test_command_param(self, ti, params):
        with patch("osm.tasks.dbt_normalize.BashOperator") as mock_bash:
            _osm_dbt_wrapper(OSM_TEST_ACTION, ti=ti, params=params)
            _, kwargs = mock_bash.call_args
            assert kwargs["bash_command"] == TEST_COMMAND
            mock_bash.return_value.execute.assert_called_once_with(context={})
