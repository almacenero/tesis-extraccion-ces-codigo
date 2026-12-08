"""
Autenticacion con Cognito (login gestionado, flujo de codigo con PKCE) y una
cookie de sesion firmada.

Roles = grupos de Cognito:
  admin      gestiona el corpus, asigna anotaciones y lanza experimentos
  anotador   anota y adjudica (Yasser, Walter, Christian)
  lector     extrae, consulta y ve resultados (tutor, tribunal)

La configuracion de Cognito se lee de SSM en el arranque, no del entorno: asi
la URL de la funcion puede figurar como callback del cliente sin crear una
dependencia circular en la pila.
"""

import base64
import os
import functools
import hashlib
import json
import secrets
import time
import urllib.parse
import urllib.request

import boto3
import jwt
from fastapi import HTTPException, Request
from itsdangerous import BadSignature, URLSafeTimedSerializer

from . import config as cfg

COOKIE = "sesion"
DURACION_S = 12 * 3600


@functools.lru_cache
def _cognito() -> dict:
    ssm = boto3.client("ssm", region_name=cfg.REGION)
    r = ssm.get_parameters_by_path(Path=cfg.PARAMETROS_COGNITO)
    valores = {p["Name"].rsplit("/", 1)[1]: p["Value"] for p in r["Parameters"]}
    valores["emisor"] = f"https://cognito-idp.{cfg.REGION}.amazonaws.com/{valores['pool_id']}"
    return valores


@functools.lru_cache
def _firmador() -> URLSafeTimedSerializer:
    secreto = boto3.client("secretsmanager", region_name=cfg.REGION).get_secret_value(
        SecretId=cfg.SECRETO_SESION_ARN)["SecretString"]
    return URLSafeTimedSerializer(secreto, salt="sesion")


@functools.lru_cache
def _jwks() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(f"{_cognito()['emisor']}/.well-known/jwks.json")


def _redireccion(request: Request) -> str:
    return f"https://{request.headers['host']}/auth/callback"


def url_login(request: Request) -> tuple:
    """(url de Cognito, verificador PKCE firmado para guardar en cookie)."""
    verificador = secrets.token_urlsafe(48)
    reto = base64.urlsafe_b64encode(hashlib.sha256(verificador.encode()).digest()).rstrip(b"=").decode()
    c = _cognito()
    params = {"response_type": "code", "client_id": c["client_id"], "redirect_uri": _redireccion(request),
              "scope": "openid email profile", "code_challenge_method": "S256", "code_challenge": reto}
    return f"https://{c['dominio']}/oauth2/authorize?{urllib.parse.urlencode(params)}", \
        _firmador().dumps(verificador)


def canjear(request: Request, codigo: str, verificador_firmado: str) -> str:
    """Canjea el codigo por tokens y devuelve la cookie de sesion firmada."""
    verificador = _firmador().loads(verificador_firmado, max_age=900)
    c = _cognito()
    datos = urllib.parse.urlencode({
        "grant_type": "authorization_code", "client_id": c["client_id"], "code": codigo,
        "redirect_uri": _redireccion(request), "code_verifier": verificador}).encode()
    peticion = urllib.request.Request(f"https://{c['dominio']}/oauth2/token", data=datos,
                                      headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(peticion, timeout=10) as r:
        tokens = json.load(r)
    clave = _jwks().get_signing_key_from_jwt(tokens["id_token"]).key
    reclamos = jwt.decode(tokens["id_token"], clave, algorithms=["RS256"], audience=c["client_id"],
                          issuer=c["emisor"])
    usuario = {"email": reclamos.get("email"), "nombre": reclamos.get("name") or reclamos.get("email"),
               "grupos": reclamos.get("cognito:groups", []), "exp": int(time.time()) + DURACION_S}
    return _firmador().dumps(usuario)


def url_logout(request: Request) -> str:
    c = _cognito()
    salida = urllib.parse.quote("https://" + request.headers["host"] + "/")
    return f"https://{c['dominio']}/logout?client_id={c['client_id']}&logout_uri={salida}"


def usuario_actual(request: Request) -> dict | None:
    if cfg.USUARIO_DEV and not os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):   # solo en local
        return {"email": cfg.USUARIO_DEV, "nombre": cfg.USUARIO_DEV, "grupos": ["admin", "anotador"]}
    valor = request.cookies.get(COOKIE)
    if not valor:
        return None
    try:
        usuario = _firmador().loads(valor, max_age=DURACION_S)
    except BadSignature:
        return None
    return usuario if usuario.get("exp", 0) > time.time() else None


def requiere(*grupos):
    """Dependencia de FastAPI: exige sesion y, si se indican, alguno de los grupos."""
    def _dep(request: Request) -> dict:
        usuario = usuario_actual(request)
        if usuario is None:
            raise HTTPException(status_code=307, headers={"Location": "/login"})
        if grupos and not set(grupos) & set(usuario["grupos"]):
            raise HTTPException(status_code=403, detail="Tu usuario no tiene permiso para esta sección.")
        return usuario
    return _dep
