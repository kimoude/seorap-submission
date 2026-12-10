"""Official ChatGPT OAuth for this single-user, loopback application."""
import base64
import hashlib
import json
import os
import secrets
from threading import RLock
from time import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

AUTH = "https://auth.openai.com"
TOKEN = AUTH + "/api/accounts/oauth/token"
RESOURCE = "https://api.openai.com/v1"
SCOPES = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
REQUIRED = {"resource.invoke", "chatgpt.tokens.use.direct"}


def request_json(url, form=None, access=None):
    headers = {"Authorization": f"Bearer {access}"} if access else {}
    request = Request(url, data=urlencode(form).encode() if form is not None else None, headers=headers)
    with urlopen(request, timeout=12) as response:
        return json.load(response)


def validate_identity(token, client, nonce):
    from jwt import PyJWKClient, decode
    discovery = request_json(AUTH + "/.well-known/openid-configuration")
    jwks = discovery["jwks_uri"]
    if not jwks.startswith(AUTH + "/"):
        raise ValueError("OpenAI 인증 키 주소를 확인하지 못했습니다.")
    key = PyJWKClient(jwks, timeout=10).get_signing_key_from_jwt(token).key
    claims = decode(token, key, algorithms=["RS256"], audience=client, issuer=AUTH,
                    options={"require": ["sub", "iat", "exp", "nonce"]})
    if not secrets.compare_digest(str(claims["nonce"]), nonce):
        raise ValueError("로그인 검증에 실패했습니다.")
    return claims


class ChatGPTSession:
    def __init__(self, directory, callback, transport=request_json, identity=validate_identity, clock=time):
        self.directory = directory
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = directory / "session.json"
        self.callback = callback
        self.transport, self.identity, self.clock = transport, identity, clock
        self.lock = RLock()
        self.pending = None
        self.enabled = False
        self.model = None
        self.saved = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {
            "host": "urn:uuid:" + str(uuid4())}
        self.model = self.saved.get('model')
        self.enabled = bool(self.model and self.saved.get('access'))
        if not self.path.exists():
            self.save(self.saved)

    def save(self, record):
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(record, stream)
        os.replace(tmp, self.path)
        self.saved = record

    def begin(self):
        with self.lock:
            state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
            client = self.saved.get("client_id", "dynamic_agent_client")
            self.pending = (state, nonce, verifier, client, self.clock() + 600)
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
            params = dict(client_id=client, ext_agent_host_id=self.saved["host"], response_type="code",
                          redirect_uri=self.callback, scope=SCOPES, resource=RESOURCE, state=state,
                          nonce=nonce, code_challenge_method="S256", code_challenge=challenge)
            if client == "dynamic_agent_client":
                params["agent_name_hint"] = "서랍"
            return AUTH + "/api/accounts/authorize?" + urlencode(params)

    def complete(self, params):
        with self.lock:
            if not self.pending:
                raise ValueError("먼저 로그인을 시작하세요.")
            state, nonce, verifier, requested, deadline = self.pending
            if self.clock() >= deadline or not secrets.compare_digest(params.get("state", ""), state):
                raise ValueError("로그인 요청이 일치하지 않거나 만료됐습니다.")
            self.pending = None
            if params.get("error"):
                raise ValueError("로그인이 취소됐거나 거절됐습니다.")
            client = params.get("client_id", requested)
            if not client.startswith("oaiapp_") or (requested != "dynamic_agent_client" and requested != client):
                raise ValueError("로그인 등록 정보를 확인하지 못했습니다.")
            result = self.transport(TOKEN, dict(grant_type="authorization_code", client_id=client,
                code=params["code"], code_verifier=verifier, redirect_uri=self.callback, resource=RESOURCE))
            claims = self.identity(result["id_token"], client, nonce)
            if self.saved.get("subject", claims["sub"]) != claims["sub"]:
                raise ValueError("기존 연결과 다른 계정입니다.")
            record = dict(self.saved, client_id=client, subject=claims["sub"], email=claims.get("email", ""))
            record.pop('model', None)
            self.save(self.tokens(record, result))
            self.enabled = False
            self.model = None

    def tokens(self, record, result):
        if result.get("token_type", "").lower() != "bearer":
            raise ValueError("인증 응답을 확인하지 못했습니다.")
        return dict(record, access=result["access_token"], refresh=result.get("refresh_token") or record.get("refresh"),
                    scopes=result.get("scope", record.get("scopes", "")), expiry=self.clock() + int(result["expires_in"]))

    def credentials(self):
        with self.lock:
            if not REQUIRED.issubset(self.saved.get("scopes", "").split()) or not self.saved.get("access"):
                raise ValueError("ChatGPT 구독 사용 권한을 승인하세요.")
            if self.clock() + 30 >= self.saved["expiry"]:
                if not self.saved.get("refresh"):
                    raise ValueError("ChatGPT에 다시 로그인하세요.")
                try:
                    result = self.transport(TOKEN, dict(grant_type="refresh_token", client_id=self.saved["client_id"],
                        refresh_token=self.saved["refresh"], resource=RESOURCE))
                except HTTPError as error:
                    if error.code not in (400, 401, 403):
                        raise
                    self.save({key: value for key, value in self.saved.items()
                               if key not in {"access", "refresh", "model", "expiry", "scopes"}})
                    self.enabled = False
                    raise ValueError("ChatGPT에 다시 로그인하세요.") from error
                self.save(self.tokens(self.saved, result))
                if not REQUIRED.issubset(self.saved["scopes"].split()):
                    self.enabled = False
                    raise ValueError("ChatGPT 구독 사용 권한을 다시 승인하세요.")
            return self.saved["access"]

    def enable(self):
        with self.lock:
            data = self.transport(RESOURCE + "/models", access=self.credentials())
            models = [model["slug"] for model in data.get("models", [])
                      if model.get("visibility") == "list" and model.get("slug")]
            if not models:
                raise ValueError("이 계정에 표시되는 구독 모델이 없습니다.")
            self.model = next((m for m in models if "mini" in m), models[0])
            self.save(dict(self.saved, model=self.model))
            self.enabled = True

    def inference(self):
        with self.lock:
            if not self.enabled:
                raise ValueError("먼저 크레딧 설정을 확인하고 AI를 켜세요.")
            return self.credentials(), self.model

    def status(self):
        with self.lock:
            connected = bool(self.saved.get("access"))
            return {"mode": "subscription" if self.enabled else "local", "connected": connected,
                    "plan_permission": REQUIRED.issubset(self.saved.get("scopes", "").split()),
                    "email": self.saved.get("email", "") if connected else ""}

    def connection_status(self):
        with self.lock:
            if self.enabled:
                try:
                    self.credentials()
                except OSError:
                    return dict(self.status(), mode="local", reconnect=True)
                except ValueError as error:
                    return dict(self.status(), mode="local", message=str(error))
            return self.status()

    def disconnect(self):
        with self.lock:
            self.enabled = False
            self.pending = None
            confirmed = True
            if self.saved.get("refresh"):
                try:
                    form = {"token": self.saved["refresh"], "token_type_hint": "refresh_token",
                            "client_id": self.saved["client_id"]}
                    discovery = self.transport(AUTH + "/.well-known/openid-configuration")
                    endpoint = discovery["revocation_endpoint"]
                    if not endpoint.startswith(AUTH + "/"):
                        raise ValueError("Invalid revocation endpoint")
                    with urlopen(Request(endpoint, data=urlencode(form).encode()), timeout=10):
                        pass
                except (OSError, KeyError, ValueError):
                    confirmed = False
            self.save({"host": self.saved["host"]})
            return confirmed
