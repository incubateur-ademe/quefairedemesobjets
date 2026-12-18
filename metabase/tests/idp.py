"""A stand-in for the Django OIDC provider, standard library only.

Serves the contract of the webapp's provider under /oidc: discovery, JWKS,
authorization code with PKCE S256 and nonce, RS256 ID tokens carrying the
user's Django groups. Users log in without a password: the test picks one with
the `test_user` query parameter of the authorization request.
"""

import base64
import hashlib
import json
import secrets
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlencode, urlsplit

ISSUER = "http://idp.test/oidc"
CLIENT_ID = "test-client"
CLIENT_SECRET = "test-secret"  # pragma: allowlist secret
USERS = {
    "member": ["metabase", "editors"],
    "outsider": ["editors"],
}


def is_probable_prime(n, rounds=40):
    if n % 2 == 0:
        return False
    d, r = n - 1, 0
    while d % 2 == 0:
        d, r = d // 2, r + 1
    for _ in range(rounds):
        x = pow(secrets.randbelow(n - 3) + 2, d, n)
        if x in (1, n - 1):
            continue
        for _ in range(r - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def prime(bits):
    while True:
        candidate = secrets.randbits(bits) | (1 << (bits - 1)) | 1
        if is_probable_prime(candidate):
            return candidate


def rsa_key(bits=2048, e=65537):
    while True:
        p, q = prime(bits // 2), prime(bits // 2)
        phi = (p - 1) * (q - 1)
        if p != q and phi % e:
            return p * q, pow(e, -1, phi)


N, D = rsa_key()
# DER prefix of a SHA-256 DigestInfo (RFC 8017, PKCS #1 v1.5)
SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")


def b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def int_bytes(n):
    return n.to_bytes((n.bit_length() + 7) // 8, "big")


def sign_jwt(claims):
    header = {"alg": "RS256", "typ": "JWT", "kid": "test"}
    signing_input = (
        f"{b64url(json.dumps(header).encode())}."
        f"{b64url(json.dumps(claims).encode())}"
    ).encode()
    digest = SHA256_PREFIX + hashlib.sha256(signing_input).digest()
    size = (N.bit_length() + 7) // 8
    padded = b"\x00\x01" + b"\xff" * (size - len(digest) - 3) + b"\x00" + digest
    signature = pow(int.from_bytes(padded, "big"), D, N).to_bytes(size, "big")
    return f"{signing_input.decode()}.{b64url(signature)}"


def claims(user):
    return {
        "sub": f"id-{user}",
        "email": f"{user}@example.test",
        "email_verified": True,
        "given_name": user.title(),
        "family_name": "Test",
        "preferred_username": user,
        "groups": USERS[user],
    }


DISCOVERY = {
    "issuer": ISSUER,
    "authorization_endpoint": f"{ISSUER}/authorize/",
    "token_endpoint": f"{ISSUER}/token/",
    "userinfo_endpoint": f"{ISSUER}/userinfo/",
    "jwks_uri": f"{ISSUER}/.well-known/jwks.json",
    "end_session_endpoint": f"{ISSUER}/logout/",
    "response_types_supported": ["code"],
    "subject_types_supported": ["public"],
    "id_token_signing_alg_values_supported": ["RS256"],
    "code_challenge_methods_supported": ["S256"],
    "token_endpoint_auth_methods_supported": [
        "client_secret_basic",
        "client_secret_post",
    ],
    "scopes_supported": ["openid", "email", "profile", "groups"],
}
JWKS = {
    "keys": [
        {
            "kty": "RSA",
            "kid": "test",
            "use": "sig",
            "alg": "RS256",
            "n": b64url(int_bytes(N)),
            "e": "AQAB",
        }
    ]
}

codes = {}  # code -> authorization request
tokens = {}  # access or refresh token -> user


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body=None, headers=()):
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        data = b""
        if body is not None:
            data = json.dumps(body).encode()
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlsplit(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/oidc/.well-known/openid-configuration":
            return self.reply(200, DISCOVERY)
        if url.path == "/oidc/.well-known/jwks.json":
            return self.reply(200, JWKS)
        if url.path == "/oidc/authorize/":
            ok = (
                query.get("client_id") == CLIENT_ID
                and query.get("response_type") == "code"
                and query.get("code_challenge_method") == "S256"
                and query.get("code_challenge")
                and query.get("nonce")
                and query.get("test_user") in USERS
            )
            if not ok:
                return self.reply(400, {"error": "invalid_request"})
            code = secrets.token_urlsafe()
            codes[code] = query
            location = f"{query['redirect_uri']}?" + urlencode(
                {"code": code, "state": query.get("state", "")}
            )
            return self.reply(302, headers=[("Location", location)])
        if url.path == "/oidc/userinfo/":
            token = self.headers.get("Authorization", "").removeprefix("Bearer ")
            if token not in tokens:
                return self.reply(401, {"error": "invalid_token"})
            return self.reply(200, claims(tokens[token]))
        return self.reply(404, {"error": "not_found"})

    def do_POST(self):
        if urlsplit(self.path).path != "/oidc/token/":
            return self.reply(404, {"error": "not_found"})
        length = int(self.headers.get("Content-Length", 0))
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(length).decode()).items()}
        client_id, client_secret = form.get("client_id"), form.get("client_secret")
        basic = self.headers.get("Authorization", "")
        if basic.startswith("Basic "):
            decoded = base64.b64decode(basic[6:]).decode()
            client_id, client_secret = (unquote(p) for p in decoded.split(":", 1))
        if (client_id, client_secret) != (CLIENT_ID, CLIENT_SECRET):
            return self.reply(401, {"error": "invalid_client"})

        nonce = None
        if form.get("grant_type") == "authorization_code":
            request = codes.pop(form.get("code"), None)
            verifier = form.get("code_verifier", "")
            if (
                request is None
                or form.get("redirect_uri") != request["redirect_uri"]
                or b64url(hashlib.sha256(verifier.encode()).digest())
                != request["code_challenge"]
            ):
                return self.reply(400, {"error": "invalid_grant"})
            user, nonce = request["test_user"], request["nonce"]
        elif form.get("grant_type") == "refresh_token":
            user = tokens.pop(form.get("refresh_token"), None)
            if user is None:
                return self.reply(400, {"error": "invalid_grant"})
        else:
            return self.reply(400, {"error": "unsupported_grant_type"})

        now = int(time.time())
        id_token = {
            "iss": ISSUER,
            "aud": CLIENT_ID,
            "iat": now,
            "exp": now + 600,
            "auth_time": now,
            **claims(user),
        }
        if nonce:
            id_token["nonce"] = nonce
        access_token, refresh_token = secrets.token_urlsafe(), secrets.token_urlsafe()
        tokens[access_token] = tokens[refresh_token] = user
        return self.reply(
            200,
            {
                "access_token": access_token,
                "token_type": "Bearer",
                "expires_in": 600,
                "refresh_token": refresh_token,
                "id_token": sign_jwt(id_token),
            },
            headers=[("Cache-Control", "no-store")],
        )


if __name__ == "__main__":
    ThreadingHTTPServer(("", 80), Handler).serve_forever()
