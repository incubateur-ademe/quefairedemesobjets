"""Django groups that the OIDC clients map to their own roles.

They reach the clients through the `groups` claim. Renaming one breaks the
mapping configured on the client side (Airflow, Metabase).
"""

METABASE = "metabase"
AIRFLOW_ADMIN = "airflow-admin"
AIRFLOW_OP = "airflow-op"
AIRFLOW_VIEWER = "airflow-viewer"

TOOL_GROUPS = [METABASE, AIRFLOW_ADMIN, AIRFLOW_OP, AIRFLOW_VIEWER]
