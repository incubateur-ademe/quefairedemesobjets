"""Flask-AppBuilder configuration of the Airflow UI login (FAB auth manager).

Read by the FAB provider from ``[fab] config_file``
(``AIRFLOW__FAB__CONFIG_FILE``, set in data-platform/Dockerfile). Only the
uppercase names end up in the Flask configuration.

Without the ``AIRFLOW_OIDC_*`` variables, nothing changes from the FAB defaults:
password login (``AUTH_DB``). See docs/reference/data-platform/airflow.md.
"""

# Imported under lowercase names: an uppercase one would land in the Flask config
from flask_appbuilder.const import AUTH_DB as _auth_db
from flask_appbuilder.const import AUTH_OAUTH as _auth_oauth
from oidc_security import REGISTRATION_ROLE as _registration_role
from oidc_security import ROLES_MAPPING as _roles_mapping
from oidc_security import OidcSecurityManager, oauth_provider, oidc_settings

_oidc = oidc_settings()

if _oidc is None:
    AUTH_TYPE = _auth_db
else:
    AUTH_TYPE = _auth_oauth
    SECURITY_MANAGER_CLASS = OidcSecurityManager
    OAUTH_PROVIDERS = [oauth_provider(_oidc)]
    # A first login creates the user, with the roles of their Django groups
    AUTH_USER_REGISTRATION = True
    AUTH_USER_REGISTRATION_ROLE = _registration_role
    AUTH_ROLES_MAPPING = _roles_mapping
    # The webapp is the source of truth: the roles follow the groups at each login
    AUTH_ROLES_SYNC_AT_LOGIN = True
