"""Claims and user checks of the OpenID Connect provider (django-oauth-toolkit)."""

from oauth2_provider.oauth2_validators import OAuth2Validator


def _is_active(user) -> bool:
    return user is not None and user.is_active


class ClaimsValidator(OAuth2Validator):
    """Puts the contract claims in the id_token and in userinfo.

    `sub` comes from the parent (str(user.pk)). Each claim is only released
    with its scope: `email`, `profile`, `groups`.
    """

    oidc_claim_scope = {**OAuth2Validator.oidc_claim_scope, "groups": "groups"}

    # No request argument: django-oauth-toolkit then lists the claims in the
    # discovery document (claims_supported).
    def get_additional_claims(self):
        return {
            "email": lambda request: request.user.email,
            # Accounts are created by an administrator, with the team member's
            # work address.
            "email_verified": lambda request: True,
            "given_name": lambda request: request.user.first_name,
            "family_name": lambda request: request.user.last_name,
            "preferred_username": lambda request: request.user.get_username(),
            "groups": lambda request: sorted(
                request.user.groups.values_list("name", flat=True)
            ),
        }

    # A user deactivated after logging in loses access at once: no code
    # exchange, no refresh (invalid_grant), no userinfo.
    def validate_code(self, client_id, code, client, request, *args, **kwargs):
        valid = super().validate_code(client_id, code, client, request, *args, **kwargs)
        return valid and _is_active(request.user)

    def validate_refresh_token(self, refresh_token, client, request, *args, **kwargs):
        valid = super().validate_refresh_token(
            refresh_token, client, request, *args, **kwargs
        )
        return valid and _is_active(request.user)

    def validate_bearer_token(self, token, scopes, request):
        valid = super().validate_bearer_token(token, scopes, request)
        return valid and _is_active(request.user)
