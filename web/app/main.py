"""
Aplicacion web del TFM: extraer y verificar, anotar el patron de referencia,
adjudicar, medir el acuerdo, lanzar experimentos y consultar la oferta.

Se ejecuta en AWS Lambda (adaptador Mangum) detras de una Function URL, y en
local con:  uvicorn app.main:app --reload   (ver web/README.md).
"""

import csv
import hashlib
import html
import io
import json
import re
import subprocess
import tempfile
import uuid
import zipfile
from collections import Counter
from pathlib import Path

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from mangum import Mangum

from . import analisis, auth, datos, extraccion, laboratorio
from . import config as cfg
from esquema import CAMPOS_ARTICULO, CAMPOS_CRITICOS, CAMPOS_TABLA, TIPOS_TRAMITE, normalizar, sanear  # noqa: E402
from evaluar import anclaje, emparejar  # noqa: E402
from texto import cuerpo  # noqa: E402

AQUI = Path(__file__).resolve().parent
app = FastAPI(title="Extracción CES", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=AQUI / "static"), name="static")
plantillas = Jinja2Templates(directory=AQUI / "templates")
# Lenguaje para quien consulta: las alertas son señales de apoyo, no veredictos (seccion 1.3).
NOMBRES_REGLAS = {"R1": "Texto y tabla resumen", "R2": "Campos de conocimiento", "R3": "Título y nivel"}
NOMBRES_ESTADOS = {"cumple": "coincide", "alerta": "posible inconsistencia", "no_aplica": "no se pudo verificar",
                   "pendiente": "sin catálogo vigente"}
plantillas.env.globals.update(NOMBRES_REGLAS=NOMBRES_REGLAS, NOMBRES_ESTADOS=NOMBRES_ESTADOS)
plantillas.env.globals.update(describir=cfg.describir, MODELOS=cfg.MODELOS, CAMPOS=CAMPOS_ARTICULO,
                              CAMPOS_CRITICOS=CAMPOS_CRITICOS, CAMPOS_TABLA=CAMPOS_TABLA,
                              TIPOS_TRAMITE=TIPOS_TRAMITE)

lector = auth.requiere()                        # cualquier usuario con sesion
anotador = auth.requiere("anotador", "admin")
admin = auth.requiere("admin")


def pagina(request: Request, plantilla: str, usuario: dict, **contexto) -> HTMLResponse:
    return plantillas.TemplateResponse(request, plantilla, {"usuario": usuario, **contexto})


@app.middleware("http")
async def mismo_origen(request: Request, siguiente):
    """Defensa CSRF: un POST con la cookie de sesion debe venir de esta misma aplicacion."""
    if request.method == "POST" and not request.url.path.startswith("/auth/"):
        origen = request.headers.get("origin") or request.headers.get("referer") or ""
        if origen and not origen.startswith(f"https://{request.headers.get('host')}") \
                and not origen.startswith(f"http://{request.headers.get('host')}"):
            return JSONResponse({"detail": "Origen no permitido."}, status_code=403)
    return await siguiente(request)


@app.exception_handler(HTTPException)
async def _errores(request: Request, exc: HTTPException):
    if exc.status_code in (301, 302, 303, 307) and exc.headers:
        # Un guardado en segundo plano no puede seguir la redireccion al login: se le avisa con 401.
        if request.method == "POST" and request.headers.get("content-type", "").startswith("application/json"):
            return JSONResponse({"detail": "Tu sesión caducó. Inicia sesión en otra pestaña y vuelve a guardar."},
                                status_code=401)
        return RedirectResponse(exc.headers["Location"], status_code=303)
    if request.headers.get("content-type", "").startswith("application/json"):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    return plantillas.TemplateResponse(request, "error.html", {"usuario": auth.usuario_actual(request),
                                       "mensaje": exc.detail}, status_code=exc.status_code)


# ── Sesion ──────────────────────────────────────────────────────────────────

@app.get("/login")
def login(request: Request):
    url, verificador = auth.url_login(request)
    r = RedirectResponse(url, status_code=303)
    r.set_cookie("pkce", verificador, max_age=900, httponly=True, secure=True, samesite="lax")
    return r


@app.get("/auth/callback")
def callback(request: Request, code: str):
    sesion = auth.canjear(request, code, request.cookies.get("pkce", ""))
    r = RedirectResponse("/", status_code=303)
    r.set_cookie(auth.COOKIE, sesion, max_age=auth.DURACION_S, httponly=True, secure=True, samesite="lax")
    r.delete_cookie("pkce")
    return r


@app.get("/logout")
def logout(request: Request):
    r = RedirectResponse(auth.url_logout(request), status_code=303)
    r.delete_cookie(auth.COOKIE)
    return r


@app.get("/", response_class=HTMLResponse)
def inicio(request: Request, usuario=Depends(lector)):
    docs = datos.documentos()
    golds = {g["pk"] for g in datos.por_tipo("GOLD")}
    return pagina(request, "inicio.html", usuario, n_docs=len(docs),
                  n_patron=sum(1 for d in docs if d.get("en_patron")), n_gold=len(golds),
                  n_exp=len(datos.por_tipo("EXP")))


# ── Extraer y verificar ─────────────────────────────────────────────────────

def resaltar(texto: str, registro: dict) -> str:
    """Texto escapado con cada valor extraido marcado donde aparece literalmente."""
    seguro = html.escape(texto)
    valores = {}
    for carrera in registro.get("carreras", []):
        for campo in CAMPOS_ARTICULO:
            v = carrera.get(campo)
            if isinstance(v, str) and len(v) >= 3 and campo != "tipo_tramite":
                valores.setdefault(v, campo)
    for valor in sorted(valores, key=len, reverse=True):
        patron = re.compile(r"\s+".join(re.escape(html.escape(p)) for p in valor.split()), re.I)
        seguro = patron.sub(lambda m: f'<mark data-campo="{valores[valor]}">{m.group(0)}</mark>', seguro)
    return seguro


def texto_de_pdf(clave: str) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        ruta = f"{tmp}/doc.pdf"
        datos.descargar_s3(clave, ruta)
        return subprocess.run(["pdftotext", "-layout", ruta, "-"], capture_output=True, text=True,
                              timeout=120).stdout


@app.get("/extraer", response_class=HTMLResponse)
def extraer_form(request: Request, usuario=Depends(lector), doc: str = ""):
    # Los documentos de prueba no se extraen: verlos antes de anotar contaminaria la evaluacion.
    a_ciegas = ciego(usuario)
    permitidos = ("prueba", "control", "calibracion") if a_ciegas else ("prueba", "control")
    return pagina(request, "extraer.html", usuario, a_ciegas=a_ciegas,
                  docs=[d for d in datos.documentos() if d.get("particion") not in permitidos], doc_sel=doc,
                  configs=cfg.configuraciones(),
                  recientes=[] if a_ciegas else sorted(datos.por_tipo("EXT"), key=lambda e: e["creado"], reverse=True)[:15])


@app.post("/extraer/subida")
def extraer_subida(usuario=Depends(lector)):
    clave = f"subidas/{uuid.uuid4().hex}.pdf"
    return JSONResponse({"clave": clave, **datos.formulario_subida(clave)})


@app.post("/extraer")
def extraer(request: Request, usuario=Depends(lector), config: str = Form(...),
            doc: str = Form(""), clave: str = Form(""), nombre: str = Form("")):
    if config not in cfg.configuraciones():
        raise HTTPException(400, "Configuración desconocida.")
    if doc:
        d = datos.documento(doc)
        if d is None:
            raise HTTPException(404, "Documento no encontrado.")
        if d.get("particion") in ("prueba", "control"):
            raise HTTPException(403, "Este documento pertenece a la partición de prueba o a su control: no se extrae "
                                     "hasta evaluar el protocolo congelado, para no contaminar la evaluación.")
        if d.get("particion") == "calibracion" and ciego(usuario):
            raise HTTPException(403, "Es un documento de calibración y tienes anotaciones pendientes: no se muestra "
                                     "la salida de un modelo antes de anotar.")
        texto, pdf_key, origen = datos.texto_de(d), d["pdf_key"], doc
    elif clave.startswith("subidas/"):
        texto, pdf_key, origen = texto_de_pdf(clave), clave, nombre or "PDF subido"
    else:
        raise HTTPException(400, "Elige un documento del corpus o sube un PDF.")
    try:
        registro, meta = extraccion.extraer(config, texto)
    except extraccion.FalloTransitorio as exc:
        raise HTTPException(503, f"El servicio del modelo no respondió a tiempo ({exc}). Intenta de nuevo en un minuto.")
    ext_id = uuid.uuid4().hex[:12]
    txt_key = f"extracciones/{ext_id}.txt"
    datos.escribir_s3(txt_key, texto)
    datos.guardar({"pk": f"EXT#{ext_id}", "sk": "META", "tipo": "EXT", "id": ext_id,
                   "creado": datos.ahora(), "usuario": usuario["email"], "config": config,
                   "origen": origen, "pdf_key": pdf_key, "txt_key": txt_key,
                   "registro": registro, "meta": meta}, "registro", "meta")
    return RedirectResponse(f"/extraccion/{ext_id}", status_code=303)


@app.get("/extraccion/{ext_id}", response_class=HTMLResponse)
def ver_extraccion(request: Request, ext_id: str, usuario=Depends(lector)):
    e = datos.obtener(f"EXT#{ext_id}", "META", "registro", "meta")
    if e is None:
        raise HTTPException(404, "Extracción no encontrada.")
    origen = datos.documento(e["origen"]) if e.get("origen", "").startswith("ces_") else None
    if e.get("usuario") != usuario["email"] and origen and origen.get("particion") and ciego(usuario):
        raise HTTPException(403, "Oculto hasta que envíes tus anotaciones asignadas.")
    texto = datos.leer_s3(e["txt_key"])
    c = cuerpo(texto)
    return pagina(request, "extraccion.html", usuario, e=e, texto=resaltar(c, e["registro"]),
                  alertas=extraccion.alertas(e["registro"]), anclaje=anclaje(e["registro"], c),
                  pdf=datos.url_lectura(e["pdf_key"]))


# ── Guia de anotacion ───────────────────────────────────────────────────────

@app.get("/guia", response_class=HTMLResponse)
def guia(request: Request, usuario=Depends(lector)):
    import markdown
    ruta = next((p for p in (cfg.DIR_EXP / "Guia_anotacion.md",
                             cfg.DIR_EXP.parent / "01_Documento" / "Guia_anotacion.md") if p.exists()), None)
    if ruta is None:
        raise HTTPException(404, "No se encontró la guía de anotación.")
    cuerpo_html = markdown.markdown(ruta.read_text(encoding="utf-8"), extensions=["tables"])
    return pagina(request, "guia.html", usuario, contenido=cuerpo_html)


# ── Corpus ──────────────────────────────────────────────────────────────────

def estado_anotacion(doc_ids: list) -> dict:
    anots = datos.por_tipo("ANOT")
    golds = {g["pk"][4:] for g in datos.por_tipo("GOLD")}
    estado = {d: {"enviadas": 0, "borradores": 0, "gold": d in golds} for d in doc_ids}
    for a in anots:
        d = a["pk"][4:]
        if d in estado:
            estado[d]["enviadas" if a["estado"] == "enviada" else "borradores"] += 1
    return estado


@app.get("/corpus", response_class=HTMLResponse)
def corpus(request: Request, usuario=Depends(lector)):
    docs = datos.documentos()
    conf = datos.obtener("CONFIG", "ANOTADORES") or {}
    return pagina(request, "corpus.html", usuario, docs=docs,
                  estado=estado_anotacion([d["id"] for d in docs]),
                  anotadores="\n".join(conf.get("emails", [])))


@app.post("/corpus/patron")
async def marcar_patron(request: Request, usuario=Depends(admin)):
    cuerpo_json = await request.json()
    seleccion, valor = set(cuerpo_json["ids"]), bool(cuerpo_json["en_patron"])
    for d in datos.documentos():
        if d["id"] in seleccion:
            d["en_patron"] = valor
            datos.guardar(d)
    return {"ok": True, "n": len(seleccion)}


@app.post("/corpus/asignar")
def asignar(usuario=Depends(admin), emails: str = Form(...)):
    """Guarda los anotadores y asigna la calibracion en parejas rotativas; el tercero adjudica."""
    anotadores = [e.strip().lower() for e in emails.split() if e.strip()]
    if len(anotadores) < 3:
        raise HTTPException(400, "Hacen falta al menos tres anotadores: dos anotan y uno adjudica.")
    datos.guardar({"pk": "CONFIG", "sk": "ANOTADORES", "tipo": "CONFIG", "creado": datos.ahora(),
                   "emails": anotadores})
    # Primero la calibracion completa; la prueba se asigna por lotes desde el Laboratorio.
    pendientes = [d for d in datos.documentos() if d.get("particion") == "calibracion" and not d.get("asignados")]
    laboratorio.asignar(pendientes, anotadores)
    return RedirectResponse("/laboratorio", status_code=303)


@app.get("/corpus/{doc_id}", response_class=HTMLResponse)
def ver_documento(request: Request, doc_id: str, usuario=Depends(lector)):
    d = datos.documento(doc_id)
    if d is None:
        raise HTTPException(404, "Documento no encontrado.")
    return pagina(request, "documento.html", usuario, d=d, texto=html.escape(cuerpo(datos.texto_de(d))),
                  pdf=datos.url_lectura(d["pdf_key"]))


# ── Anotacion ───────────────────────────────────────────────────────────────

@app.get("/anotar", response_class=HTMLResponse)
def anotar_lista(request: Request, usuario=Depends(anotador)):
    yo = usuario["email"].lower()
    docs = [d for d in datos.documentos() if yo in d.get("asignados", [])]
    mias = {a["pk"][4:]: a["estado"] for a in datos.por_tipo("ANOT") if a["sk"] == f"ANOT#{yo}"}
    por_adjudicar = []
    estado = estado_anotacion([d["id"] for d in datos.documentos()])
    for d in datos.documentos():
        if d.get("adjudicador") == yo and estado[d["id"]]["enviadas"] >= 2:
            por_adjudicar.append((d, estado[d["id"]]["gold"]))
    docs.sort(key=lambda d: (d.get("modo") == "verificada", d.get("orden", 0) if d.get("modo") == "verificada" else 0))
    pre = {p["pk"][4:] for p in datos.por_tipo("PRE")}
    return pagina(request, "anotar_lista.html", usuario, docs=docs, mias=mias, por_adjudicar=por_adjudicar, pre=pre)


TAMANO_MAXIMO_REGISTRO = 200_000      # caracteres; un registro real ocupa unos pocos KB


def registro_recibido(cuerpo_json: dict) -> dict:
    """Valida lo que envia el editor antes de guardarlo: objeto con carreras y tamano acotado."""
    registro = cuerpo_json.get("registro")
    if not isinstance(registro, dict) or not isinstance(registro.get("carreras"), list):
        raise HTTPException(400, "El registro enviado no tiene la forma esperada.")
    if len(json.dumps(registro, ensure_ascii=False)) > TAMANO_MAXIMO_REGISTRO:
        raise HTTPException(400, "El registro enviado es demasiado grande.")
    limpio, descartadas = sanear(registro)
    if descartadas:
        raise HTTPException(400, "Hay carreras mal formadas en el registro.")
    return limpio


ETIQUETAS_CALIDAD = {"digital": "Digital (PDF con texto)", "optico_legible": "Óptico legible",
                     "optico_degradado": "Óptico degradado"}


def calidad_recibida(cuerpo_json: dict, exigir: bool) -> str | None:
    """Etiqueta de calidad del texto (guía, D5). Es obligatoria al enviar o adjudicar."""
    c = cuerpo_json.get("calidad")
    if c not in ETIQUETAS_CALIDAD:
        if exigir:
            raise HTTPException(422, "Falta la calidad del texto del documento.")
        return None
    return c


def _vacio() -> dict:
    return {"codigo_resolucion": None, "fecha": None, "carreras": []}


@app.get("/anotar/{doc_id}", response_class=HTMLResponse)
def anotar(request: Request, doc_id: str, usuario=Depends(anotador)):
    yo = usuario["email"].lower()
    d = datos.documento(doc_id)
    if d is None or yo not in d.get("asignados", []):
        raise HTTPException(403, "Este documento no está asignado a tu usuario.")
    a = datos.obtener(f"DOC#{doc_id}", f"ANOT#{yo}", "registro", "revisados")
    # Verificacion asistida: se parte de la preanotacion y se revisan los campos marcados.
    pre = datos.obtener(f"DOC#{doc_id}", "PRE", "registro", "marcas", "notas", "avisos") if d.get("modo") == "verificada" else None
    verificacion = None
    if pre:
        verificacion = {"marcas": pre.get("marcas") or [], "control": bool(pre.get("control")),
                        "carreras": len(pre["registro"].get("carreras", [])), "notas": pre.get("notas") or {},
                        "avisos": pre.get("avisos") or {}}
    return pagina(request, "anotar.html", usuario, d=d, texto=html.escape(cuerpo(datos.texto_de(d))),
                  registro=a["registro"] if a else (pre["registro"] if pre else _vacio()),
                  estado=a["estado"] if a else ("preanotada" if pre else "nueva"),
                  verificacion=verificacion, pdf=datos.url_lectura(d["pdf_key"]) if d.get("modo") == "verificada" else None,
                  revisados=(a or {}).get("revisados") or [],
                  calidad=(a or {}).get("calidad") or ("digital" if d.get("clase") == "digital" else None),
                  calidades=[],
                  alternativas={}, destino=f"/anotar/{doc_id}", modo="anotar")


@app.post("/anotar/{doc_id}")
async def guardar_anotacion(request: Request, doc_id: str, usuario=Depends(anotador)):
    yo = usuario["email"].lower()
    d = datos.documento(doc_id)
    if d is None or yo not in d.get("asignados", []):
        raise HTTPException(403, "Este documento no está asignado a tu usuario.")
    previa = datos.obtener(f"DOC#{doc_id}", f"ANOT#{yo}")
    if previa and previa["estado"] == "enviada":
        raise HTTPException(409, "La anotación ya fue enviada y no se puede modificar.")
    cuerpo_json = await request.json()
    estado = "enviada" if cuerpo_json.get("estado") == "enviada" else "borrador"
    verificada = d.get("modo") == "verificada"
    if verificada and estado == "enviada" and d.get("particion") == "prueba" and hay_protocolo():
        raise HTTPException(409, "Ya hay un protocolo evaluado: el patrón de prueba no se modifica.")
    registro = registro_recibido(cuerpo_json)
    calidad = calidad_recibida(cuerpo_json, exigir=estado == "enviada")
    revisados = [str(k) for k in cuerpo_json.get("revisados", [])][:5000]
    datos.guardar({"pk": f"DOC#{doc_id}", "sk": f"ANOT#{yo}", "tipo": "ANOT", "creado": datos.ahora(),
                   "usuario": yo, "estado": estado, "registro": registro,
                   "calidad": calidad, "revisados": revisados}, "registro", "revisados")
    if verificada and estado == "enviada":
        # Una sola anotacion verificada: pasa a ser el patron. Se guarda que cambio la persona
        # respecto de la preanotacion, para reportar la tasa de correccion (Cap. 3).
        pre = datos.obtener(f"DOC#{doc_id}", "PRE", "registro", "marcas")
        resumen = {"preanotada": bool(pre)}
        if pre:
            resumen.update(control=bool(pre.get("control")), marcas=pre.get("marcas") or [],
                           campos=len(laboratorio.aplanar(pre["registro"])),
                           cambios=laboratorio.cambios_verificacion(pre["registro"], registro))
        datos.guardar({"pk": f"DOC#{doc_id}", "sk": "GOLD", "tipo": "GOLD", "creado": datos.ahora(),
                       "descartadas": "[]", "adjudicador": yo, "origen": "verificada", "registro": registro,
                       "calidad": calidad, "decisiones": {}, "verificacion": resumen},
                      "registro", "decisiones", "verificacion")
    return {"ok": True, "estado": estado}


# ── Adjudicacion ────────────────────────────────────────────────────────────

def _alternativas(a: dict, b: dict) -> tuple:
    """Registro base (A) y, por campo con desacuerdo, los valores de A y B."""
    base, alternativas = json.loads(json.dumps(a)), {}
    for k in ("codigo_resolucion", "fecha"):
        if normalizar(a.get(k)) != normalizar(b.get(k)):
            alternativas[k] = [a.get(k), b.get(k)]
    pares = emparejar(a.get("carreras", []), b.get("carreras", []))
    base["carreras"] = []
    for i, (ca, cb) in enumerate(pares):
        base["carreras"].append(json.loads(json.dumps(ca or cb)))
        if not ca or not cb:                       # carrera que solo anoto una de las dos personas
            alternativas[f"{i}._solo"] = "B" if not ca else "A"
        for campo in CAMPOS_ARTICULO + ["itinerarios"]:
            if normalizar(ca.get(campo)) != normalizar(cb.get(campo)):
                alternativas[f"{i}.{campo}"] = [ca.get(campo), cb.get(campo)]
        ta, tb = ca.get("tabla_resumen") or {}, cb.get("tabla_resumen") or {}
        for campo in CAMPOS_TABLA:
            if normalizar(ta.get(campo)) != normalizar(tb.get(campo)):
                alternativas[f"{i}.tabla_resumen.{campo}"] = [ta.get(campo), tb.get(campo)]
    return base, alternativas


@app.get("/adjudicar/{doc_id}", response_class=HTMLResponse)
def adjudicar(request: Request, doc_id: str, usuario=Depends(anotador)):
    yo = usuario["email"].lower()
    d = datos.documento(doc_id)
    if d is None or (d.get("adjudicador") != yo and "admin" not in usuario["grupos"]):
        raise HTTPException(403, "No eres el adjudicador de este documento.")
    anots = [a for a in datos.bajo(f"DOC#{doc_id}", "ANOT#", "registro") if a["estado"] == "enviada"]
    if len(anots) < 2:
        raise HTTPException(409, "Faltan anotaciones enviadas para adjudicar.")
    gold = datos.obtener(f"DOC#{doc_id}", "GOLD", "registro")
    orden = {u: i for i, u in enumerate(d.get("asignados", []))}
    anots.sort(key=lambda a: orden.get(a["usuario"], 99))          # A y B en el orden de asignacion
    base, alternativas = _alternativas(anots[0]["registro"], anots[1]["registro"])
    calidades = [a.get("calidad") for a in anots[:2]]
    calidad = (gold or {}).get("calidad") or (calidades[0] if calidades[0] == calidades[1] else None)
    registro, descartadas = (gold["registro"] if gold else base), []
    if gold:
        # Las carreras descartadas no estan en el patron guardado: se reponen en su posicion
        # para que los desacuerdos, que se identifican por posicion, sigan alineados.
        try:
            descartadas = sorted({int(i) for i in json.loads(gold.get("descartadas") or "[]")})
        except (TypeError, ValueError):
            descartadas = []
        descartadas = [i for i in descartadas if 0 <= i < len(base["carreras"])]
        registro = json.loads(json.dumps(registro))
        for i in descartadas:
            registro["carreras"].insert(min(i, len(registro["carreras"])), base["carreras"][i])
    return pagina(request, "anotar.html", usuario, d=d, texto=html.escape(cuerpo(datos.texto_de(d))),
                  registro=registro, estado="adjudicada" if gold else "nueva", descartadas=descartadas,
                  alternativas=alternativas, destino=f"/adjudicar/{doc_id}", modo="adjudicar", revisados=[],
                  calidad=calidad, calidades=calidades if calidades[0] != calidades[1] else [],
                  anotadores=[a["usuario"] for a in anots])


@app.post("/adjudicar/{doc_id}")
async def guardar_gold(request: Request, doc_id: str, usuario=Depends(anotador)):
    yo = usuario["email"].lower()
    d = datos.documento(doc_id)
    if d is None or (d.get("adjudicador") != yo and "admin" not in usuario["grupos"]):
        raise HTTPException(403, "No eres el adjudicador de este documento.")
    if d.get("particion") == "prueba" and hay_protocolo():
        raise HTTPException(409, "Ya hay un protocolo evaluado: el patrón de prueba no se modifica, "
                                 "porque cambiaría las cifras reportadas.")
    cuerpo_json = await request.json()
    descartadas = cuerpo_json.get("descartadas") or []
    if not isinstance(descartadas, list) or not all(isinstance(i, int) and 0 <= i < 500 for i in descartadas):
        raise HTTPException(400, "La lista de carreras descartadas no tiene la forma esperada.")
    datos.guardar({"pk": f"DOC#{doc_id}", "sk": "GOLD", "tipo": "GOLD", "creado": datos.ahora(),
                   "descartadas": json.dumps(sorted(set(descartadas))),
                   "adjudicador": yo, "registro": registro_recibido(cuerpo_json),
                   "calidad": calidad_recibida(cuerpo_json, exigir=True),
                   "decisiones": cuerpo_json.get("decisiones", {})}, "registro", "decisiones")
    return {"ok": True, "estado": "adjudicada"}


def pares_anotacion(particion: str | None = None) -> dict:
    """{doc_id: (anotacion_a, anotacion_b)} con las dos anotaciones enviadas, en el orden
    de la asignacion (no en el orden arbitrario en que llegaron)."""
    docs = {d["id"]: d for d in datos.documentos()}
    por_doc = {}
    for a in datos.por_tipo("ANOT"):
        if a["estado"] == "enviada":
            por_doc.setdefault(a["pk"][4:], {})[a["usuario"]] = json.loads(a["registro"])
    salida = {}
    for doc_id, regs in por_doc.items():
        d = docs.get(doc_id, {})
        if particion and d.get("particion") != particion:
            continue
        orden = [u for u in d.get("asignados", []) if u in regs] or sorted(regs)
        if len(orden) >= 2:
            salida[doc_id] = (regs[orden[0]], regs[orden[1]])
    return salida


@app.get("/acuerdo", response_class=HTMLResponse)
def ver_acuerdo(request: Request, usuario=Depends(lector)):
    bloques = []
    docs = {d["id"]: d for d in datos.documentos()}
    validada = calidad_validada()
    for particion, titulo in (("calibracion", "Calibración"), ("prueba", "Prueba")):
        pares = pares_anotacion(particion)
        cal = calidades_anotadas(particion)
        # Reclasificacion: estrato del sorteo (regla provisional) frente a la calidad adjudicada.
        reclas = Counter((docs[d].get("estrato"), c) for d, c in validada.items()
                         if docs.get(d, {}).get("particion") == particion and docs[d].get("estrato"))
        bloques.append({"titulo": titulo, "n_docs": len(pares), "acuerdo": analisis.acuerdo(pares),
                        "calidad": {"n": len(cal), "kappa": analisis.kappa(list(cal.values())) if cal else None,
                                    "exacta": sum(a == b for a, b in cal.values()) / len(cal) if cal else None},
                        "reclasificacion": {f"{a}|{b}": n for (a, b), n in reclas.items()}})
    return pagina(request, "acuerdo.html", usuario, bloques=bloques, ESTRATOS=laboratorio.ESTRATOS,
                  umbrales=analisis.umbrales(analisis.acuerdo(pares_anotacion("prueba"))))


def hay_protocolo() -> bool:
    return bool(datos.por_tipo("PROT"))


@app.get("/exportar/patron.zip")
def exportar_patron(usuario=Depends(admin)):
    """Un JSON por documento para versionar en 03_Datos/anotados/. La prueba solo se
    exporta despues de congelar un protocolo, para no exponerla durante el desarrollo."""
    docs = {d["id"]: d for d in datos.documentos()}
    liberada = hay_protocolo()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for g in datos.por_tipo("GOLD"):
            doc_id = g["pk"][4:]
            if docs.get(doc_id, {}).get("particion") == "prueba" and not liberada:
                continue
            z.writestr(f"{doc_id}.json", json.dumps(json.loads(g["registro"]), ensure_ascii=False, indent=2))
    return Response(buffer.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": "attachment; filename=patron_referencia.zip"})


# ── Experimentos ────────────────────────────────────────────────────────────

def calidades_anotadas(particion: str) -> dict:
    """{doc_id: (calidad_a, calidad_b)} de las anotaciones enviadas, en el orden de asignacion."""
    docs = {d["id"]: d for d in datos.documentos() if d.get("particion") == particion}
    por_doc = {}
    for a in datos.por_tipo("ANOT"):
        if a["estado"] == "enviada" and a.get("calidad") and a["pk"][4:] in docs:
            por_doc.setdefault(a["pk"][4:], {})[a["usuario"]] = a["calidad"]
    salida = {}
    for doc_id, c in por_doc.items():
        orden = [u for u in docs[doc_id].get("asignados", []) if u in c] or sorted(c)
        if len(orden) >= 2:
            salida[doc_id] = (c[orden[0]], c[orden[1]])
    return salida


def calidad_validada() -> dict:
    """Calidad adjudicada por documento (la que define el estrato en el analisis)."""
    return {g["pk"][4:]: g["calidad"] for g in datos.por_tipo("GOLD") if g.get("calidad")}


def patrones() -> dict:
    """Patron adjudicado por documento; cada gemelo degradado hereda el de su original."""
    golds = {g["pk"][4:]: json.loads(g["registro"]) for g in datos.por_tipo("GOLD")}
    for d in datos.documentos():
        if d.get("particion") == "control" and d.get("control_de") in golds:
            golds[d["id"]] = golds[d["control_de"]]
    return golds


def ciego(usuario: dict) -> bool:
    """Un anotador con anotaciones pendientes no ve salidas de modelos (anotacion ciega)."""
    if "anotador" not in usuario["grupos"]:
        return False
    yo = usuario["email"].lower()
    enviadas = {a["pk"][4:] for a in datos.por_tipo("ANOT") if a["sk"] == f"ANOT#{yo}" and a["estado"] == "enviada"}
    return any(yo in d.get("asignados", []) and d["id"] not in enviadas for d in datos.documentos())


def exigir_vista(usuario: dict) -> None:
    if ciego(usuario):
        raise HTTPException(403, "Oculto hasta que envíes tus anotaciones asignadas: ver salidas de los "
                                 "modelos antes de anotar sesgaría el patrón de referencia.")


@app.get("/experimentos", response_class=HTMLResponse)
def experimentos(request: Request, usuario=Depends(lector)):
    exigir_vista(usuario)
    exps = sorted(datos.por_tipo("EXP"), key=lambda e: e["creado"], reverse=True)
    for e in exps:
        e["hechos"] = datos.contar(e["pk"], "RES#")
        e["configs"] = json.loads(e["configs"])
    return pagina(request, "experimentos.html", usuario, exps=exps, configs=cfg.configuraciones())


@app.post("/experimentos")
async def lanzar(request: Request, usuario=Depends(admin)):
    """Corrida de laboratorio. La particion de prueba no se elige aqui: solo con un protocolo congelado."""
    form = await request.form()
    configs = [c for c in form.getlist("configs") if c in cfg.configuraciones()]
    conjunto = form.get("conjunto", "calibracion")
    version = int(form.get("instruccion") or laboratorio.instrucciones()[-1]["version"])
    if laboratorio.instruccion(version) is None:
        raise HTTPException(400, "Versión de instrucción inexistente.")
    if conjunto == "calibracion":
        docs = [d["id"] for d in datos.documentos() if d.get("particion") == "calibracion"]
    elif conjunto == "fuera_de_muestra":
        # Para poblar «Mi institucion»: todo el corpus salvo la muestra, que no se toca fuera del protocolo.
        docs = [d["id"] for d in datos.documentos() if not d.get("particion")]
    else:
        raise HTTPException(400, "La partición de prueba solo se evalúa congelando un protocolo.")
    if not configs or not docs:
        raise HTTPException(400, "Elige al menos una configuración y un conjunto con documentos.")
    estimado = cfg.costo_estimado(configs, len(docs))
    if estimado > cfg.COSTO_CONFIRMAR_USD and form.get("confirmar_costo") != "si":
        raise HTTPException(400, f"Costo estimado USD {estimado:.2f} (más de {cfg.COSTO_CONFIRMAR_USD}): "
                                 "marca «Confirmo el costo» para lanzar.")
    exp_id = _crear_experimento(usuario, form.get("nombre"), conjunto, configs, docs, version)
    return RedirectResponse(f"/experimentos/{exp_id}", status_code=303)


def _crear_experimento(usuario: dict, nombre: str | None, conjunto: str, configs: list, docs: list,
                       version: int, protocolo: str | None = None) -> str:
    exp_id = datos.ahora().replace(":", "").replace("-", "")[:15] + "-" + uuid.uuid4().hex[:4]
    datos.guardar({"pk": f"EXP#{exp_id}", "sk": "META", "tipo": "EXP", "id": exp_id,
                   "creado": datos.ahora(), "usuario": usuario["email"], "nombre": nombre or exp_id,
                   "conjunto": conjunto, "instruccion": version, "protocolo": protocolo,
                   "version_codigo": cfg.VERSION_CODIGO,
                   "configs": configs, "total": len(configs) * len(docs)}, "configs")
    datos.encolar([{"exp": exp_id, "config": c, "doc": d, "instr": version} for c in configs for d in docs])
    return exp_id


def resultados(exp_id: str) -> tuple:
    exp = datos.obtener(f"EXP#{exp_id}", "META", "configs")
    if exp is None:
        raise HTTPException(404, "Experimento no encontrado.")
    res = datos.bajo(f"EXP#{exp_id}", "RES#", "registro", "meta", "original")
    for r in res:
        # Resultados anteriores a la validacion: se calcula aqui con la misma regla que el trabajador.
        if "esquema_valido" not in r["meta"]:
            r["meta"]["esquema_valido"], r["meta"]["violacion"] = analisis.validar(r["registro"])
        r["registro"], descartadas = sanear(r.get("original") or r["registro"])
        r["meta"].setdefault("carreras_descartadas", descartadas)
    return exp, res


def _operacion(config: str, rs: dict) -> dict:
    metas = [r["meta"] for r in rs.values()]
    lat = [m.get("latencia_s") for m in metas if m.get("latencia_s") is not None]
    tin = [m.get("tokens_entrada") for m in metas if m.get("tokens_entrada")]
    tout = [m.get("tokens_salida") for m in metas if m.get("tokens_salida")]
    costos = [cfg.costo_usd(config, m.get("tokens_entrada"), m.get("tokens_salida")) for m in metas]
    completos = bool(costos) and None not in costos
    return {"config": config, "hechos": len(rs), "errores": sum(1 for m in metas if m.get("error")),
            "truncadas": sum(1 for m in metas if m.get("stop_reason") == "max_tokens"),
            "costo_doc": sum(costos) / len(costos) if completos else None,
            "costo_total": sum(costos) if completos else None,
            "validos": sum(1 for m in metas if m.get("esquema_valido")),
            "violaciones": dict(Counter(m["violacion"] for m in metas if m.get("violacion"))),
            "latencia": sum(lat) / len(lat) if lat else None,
            "tokens_in": sum(tin) / len(tin) if tin else None,
            "tokens_out": sum(tout) / len(tout) if tout else None}


def calcular_experimento(exp: dict, res: list, repeticiones: int = 500) -> dict:
    """Todas las cifras de un experimento frente al patron, como en el Cap. 4.

    La base pareada son los documentos con patron que TODAS las configuraciones ya
    procesaron. Los gemelos de control no entran en las cifras globales: se
    analizan aparte, pareados con su documento digital original.
    """
    docs = {d["id"]: d for d in datos.documentos()}
    golds = patrones()
    por_config = {}
    for r in res:
        por_config.setdefault(r["config"], {})[r["doc"]] = r
    procesados = [set(por_config.get(c, {})) for c in exp["configs"]]
    comunes = sorted(set.intersection(*procesados) & set(golds)) if procesados and all(procesados) else []
    reales = [d for d in comunes if docs.get(d, {}).get("particion") != "control"]
    gemelos = [d for d in comunes if docs.get(d, {}).get("particion") == "control"
               and docs[d].get("control_de") in reales]
    # Posestratificacion: el estrato es la calidad adjudicada por los anotadores (κ reportado en
    # /acuerdo); si falta, el del sorteo (regla provisional, Tabla 8 del Cap. 3).
    validada = calidad_validada()
    sorteo = {d: docs[d].get("estrato") or laboratorio.estrato(docs[d]) for d in reales}
    estrato_de = {d: validada.get(d) or sorteo[d] for d in reales}
    reclasificados = sum(1 for d in reales if d in validada and validada[d] != sorteo[d])
    umbral = analisis.umbrales(analisis.acuerdo(pares_anotacion("prueba")))
    cache = {}

    def texto(doc_id: str) -> str:
        if doc_id not in cache:
            cache[doc_id] = cuerpo(datos.texto_de(docs[doc_id]))
        return cache[doc_id]

    # Ponderacion (seccion 1.6): la muestra sobrerrepresenta los escaneados; el peso de cada
    # estrato es su numero de articulos en el marco = resoluciones del marco x carreras medias
    # por resolucion observadas en la muestra analizada.
    marco = Counter(laboratorio.estrato(d) for d in laboratorio.candidatos())
    carreras_medias = {e: (sum(len(golds[d].get("carreras", [])) for d in reales if estrato_de[d] == e)
                           / max(1, sum(1 for d in reales if estrato_de[d] == e))) for e in laboratorio.ESTRATOS}
    pesos = {e: marco.get(e, 0) * carreras_medias[e] for e in laboratorio.ESTRATOS}

    filas, docs_por_config = [], {}
    for config in exp["configs"]:
        rs = por_config.get(config, {})
        fila = _operacion(config, rs)
        if reales:
            pares = [(golds[d], rs[d]["registro"], texto(d)) for d in reales]
            docs_por_config[config] = [(d, golds[d], rs[d]["registro"]) for d in reales]
            fila.update(analisis.resumen_config(pares, umbral))
            fila["ic"] = analisis.ic_por_campo(pares, [estrato_de[d] for d in reales], repeticiones)
            fila["propagacion"] = analisis.propagacion([(g, p) for g, p, _ in pares])
            fila["por_estrato"] = {}
            for e in laboratorio.ESTRATOS:
                sub = [x for d, x in zip(reales, pares) if estrato_de[d] == e]
                if sub:
                    r_e = analisis.resumen_config(sub, umbral)
                    fila["por_estrato"][e] = {"f1_critico": r_e["f1_critico"], "f1_minimo": r_e["f1_minimo"],
                                              "n_documentos": len(sub),
                                              "propagacion": analisis.propagacion([(g, p) for g, p, _ in sub])}
            validos = {e: x["f1_critico"] for e, x in fila["por_estrato"].items() if x["f1_critico"] is not None}
            suma = sum(pesos[e] for e in validos)
            fila["f1_ponderado"] = sum(pesos[e] * v for e, v in validos.items()) / suma if suma else None
            fila["reconstruccion"] = analisis.reconstruccion(pares) if config != "E1" else None
        if gemelos:
            original = [(golds[d], rs[docs[d]["control_de"]]["registro"], texto(docs[d]["control_de"])) for d in gemelos]
            degradado = [(golds[d], rs[d]["registro"], texto(d)) for d in gemelos]
            fila["control"] = analisis.control_pareado(original, degradado, umbral, repeticiones)
        filas.append(fila)
    return {"filas": filas, "n_comunes": len(reales), "n_gemelos": len(gemelos),
            "por_estrato_n": dict(Counter(estrato_de.values())),
            "con_calidad_validada": sum(1 for d in reales if d in validada), "reclasificados": reclasificados,
            "umbrales": umbral, "superioridad": analisis.superioridad(docs_por_config, estrato_de),
            "mejor": analisis.mejor_configuracion(filas),
            "pesos": {e: round(w, 1) for e, w in pesos.items()},
            "huella_patron": hashlib.sha256(json.dumps({d: golds[d] for d in reales}, sort_keys=True,
                                                       ensure_ascii=False).encode()).hexdigest()[:16]}


@app.get("/experimentos/{exp_id}", response_class=HTMLResponse)
def ver_experimento(request: Request, exp_id: str, usuario=Depends(lector)):
    exigir_vista(usuario)
    exp, res = resultados(exp_id)
    congelado = datos.obtener(f"EXP#{exp_id}", "RESUMEN", "calculo")
    calculo = congelado["calculo"] if congelado else calcular_experimento(exp, res)
    return pagina(request, "experimento.html", usuario, exp=exp, hechos=len(res), congelado=congelado,
                  fuente_precios=cfg.FUENTE_PRECIOS, **calculo)


@app.post("/experimentos/{exp_id}/congelar")
def congelar_resultados(exp_id: str, usuario=Depends(admin)):
    """Guarda las cifras definitivas (2.000 replicas) con la huella del patron y la version
    del codigo: el Cap. 4 se reporta con este calculo y no cambia aunque luego cambie algo."""
    exp, res = resultados(exp_id)
    if len(res) < int(exp["total"]):
        raise HTTPException(409, "El experimento aún no termina.")
    if datos.obtener(f"EXP#{exp_id}", "RESUMEN"):
        raise HTTPException(409, "Los resultados de este experimento ya están congelados.")
    calculo = calcular_experimento(exp, res, repeticiones=2000)
    datos.guardar({"pk": f"EXP#{exp_id}", "sk": "RESUMEN", "tipo": "RESUMEN", "creado": datos.ahora(),
                   "usuario": usuario["email"], "version_codigo": cfg.VERSION_CODIGO,
                   "calculo": json.loads(json.dumps(calculo, default=str))}, "calculo")
    return RedirectResponse(f"/experimentos/{exp_id}", status_code=303)


@app.get("/experimentos/{exp_id}/errores", response_class=HTMLResponse)
def ver_errores(request: Request, exp_id: str, config: str, campo: str = "", usuario=Depends(lector)):
    """Analisis de errores de una configuracion frente al patron: que se esperaba y que salio."""
    exigir_vista(usuario)
    exp, res = resultados(exp_id)
    todos = laboratorio.errores([r for r in res if r["config"] == config], patrones())
    lista = [e for e in todos if not campo or e["campo"] == campo]
    return pagina(request, "errores.html", usuario, exp=exp, config=config, campo=campo, errores=lista[:400],
                  total=len(lista), tipos=laboratorio.tipos_de_error(lista),
                  por_campo=Counter(e["campo"] for e in todos))


@app.get("/experimentos/{exp_id}/resultados.csv")
def exportar_experimento(exp_id: str, usuario=Depends(lector)):
    exigir_vista(usuario)
    exp, res = resultados(exp_id)
    salida = io.StringIO()
    w = csv.writer(salida)
    w.writerow(["config", "documento", "carrera_n"] + CAMPOS_ARTICULO + ["latencia_s", "tokens_entrada",
                                                                          "tokens_salida", "error"])
    for r in sorted(res, key=lambda r: (r["config"], r["doc"])):
        carreras = r["registro"].get("carreras") or [{}]
        for i, c in enumerate(carreras):
            w.writerow([r["config"], r["doc"], i + 1] + [c.get(k) for k in CAMPOS_ARTICULO] +
                       [r["meta"].get("latencia_s"), r["meta"].get("tokens_entrada"),
                        r["meta"].get("tokens_salida"), r["meta"].get("error")])
    return StreamingResponse(iter([salida.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f"attachment; filename={exp_id}.csv"})


# ── Laboratorio ─────────────────────────────────────────────────────────────

@app.get("/laboratorio", response_class=HTMLResponse)
def ver_laboratorio(request: Request, usuario=Depends(lector)):
    from collections import Counter
    docs = datos.documentos()
    golds = {g["pk"][4:] for g in datos.por_tipo("GOLD")}
    muestra = Counter((d.get("particion"), d.get("estrato")) for d in docs if d.get("particion"))
    adjudicados = Counter(d.get("particion") for d in docs if d.get("particion") and d["id"] in golds)
    disponibles = Counter(laboratorio.estrato(d) for d in laboratorio.candidatos())
    exps = sorted(datos.por_tipo("EXP"), key=lambda e: e["creado"], reverse=True)
    for e in exps:
        e["configs"] = json.loads(e["configs"])
        e["hechos"] = datos.contar(e["pk"], "RES#")
    return pagina(request, "laboratorio.html", usuario, muestra=muestra, adjudicados=adjudicados,
                  progreso=laboratorio.progreso(), cuota=laboratorio.CUOTA_ARTICULOS,
                  calibracion_asignada=sum(1 for d in docs if d.get("particion") == "calibracion" and d.get("asignados")),
                  disponibles=disponibles, estratos=laboratorio.ESTRATOS, cuotas=laboratorio.CUOTAS_PRUEBA,
                  instrucciones=laboratorio.instrucciones(), protocolos=laboratorio.protocolos(),
                  instruccion_congelada=laboratorio.prueba_iniciada(),
                  exps=exps, configs=cfg.configuraciones())


@app.post("/laboratorio/lote")
def asignar_lote(usuario=Depends(admin), por_estrato: int = Form(10)):
    conf = datos.obtener("CONFIG", "ANOTADORES") or {}
    if len(conf.get("emails", [])) < 3:
        raise HTTPException(400, "Primero guarda los tres anotadores en Corpus → Administrar.")
    laboratorio.ordenar_prueba()
    # Prueba con verificacion asistida: una persona por documento (desviacion declarada en el Cap. 3).
    # Solo se asignan documentos ya preanotados, y en orden: se corta en el primero que no lo esta.
    con_pre = {p["pk"][4:] for p in datos.por_tipo("PRE")}
    lote, cortado = [], set()
    for d in laboratorio.siguiente_lote(max(1, min(por_estrato, 50))):
        if d["estrato"] in cortado or d["id"] not in con_pre:
            cortado.add(d["estrato"])
            continue
        lote.append(d)
    laboratorio.asignar_verificacion(lote, conf["emails"])
    return RedirectResponse("/laboratorio", status_code=303)


@app.post("/laboratorio/muestra")
def generar_muestra(usuario=Depends(admin), semilla: int = Form(42)):
    try:
        laboratorio.generar_muestra(semilla)
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    return RedirectResponse("/laboratorio", status_code=303)


@app.get("/laboratorio/instrucciones/{version}", response_class=HTMLResponse)
def ver_instruccion(request: Request, version: int, usuario=Depends(lector)):
    instr = laboratorio.instruccion(version)
    if instr is None:
        raise HTTPException(404, "Versión inexistente.")
    import difflib
    previa = laboratorio.instruccion(version - 1)
    diff = "\n".join(difflib.unified_diff((previa or {}).get("texto", "").splitlines(), instr["texto"].splitlines(),
                                          f"v{version - 1}", f"v{version}", lineterm="")) if previa else ""
    return pagina(request, "instruccion.html", usuario, instr=instr, diff=diff)


@app.post("/laboratorio/instrucciones")
def nueva_instruccion(usuario=Depends(anotador), texto: str = Form(...), nota: str = Form(...)):
    """Nueva version. Las versiones no se editan: cada corrida queda ligada al texto exacto que uso.

    Se bloquea en cuanto se adjudica el primer documento de prueba: desde ahi los
    autores conocen el patron de prueba y ajustar la instruccion lo contaminaria."""
    if laboratorio.prueba_iniciada():
        raise HTTPException(409, "La instrucción está congelada: ya se adjudicaron documentos de prueba.")
    version = laboratorio.crear_instruccion(texto, usuario["email"], nota)
    return RedirectResponse(f"/laboratorio/instrucciones/{version}", status_code=303)


@app.post("/laboratorio/congelar")
async def congelar(request: Request, usuario=Depends(admin)):
    form = await request.form()
    configs = [c for c in form.getlist("configs") if c in cfg.configuraciones()]
    version = int(form.get("instruccion"))
    if form.get("confirmacion", "").strip().upper() != "CONGELAR":
        raise HTTPException(400, "Escribe CONGELAR para confirmar: la prueba se evalúa una sola vez por protocolo.")
    estado = laboratorio.progreso()
    faltan = [f"{e} ({p['articulos']}/{laboratorio.CUOTA_ARTICULOS})" for e, p in estado.items() if not p["completo"]]
    if faltan:
        raise HTTPException(409, "Aún no se completa la cuota de artículos adjudicados: " + ", ".join(faltan))
    analizados = set(laboratorio.documentos_analizados())
    docs = sorted(analizados)
    # Gemelos degradados de los digitales analizados: separan el efecto de la calidad del del periodo.
    docs += [d["id"] for d in datos.documentos() if d.get("particion") == "control" and d.get("control_de") in analizados]
    if not configs or not docs:
        raise HTTPException(400, "Hacen falta configuraciones y documentos adjudicados de prueba.")
    try:
        clave = laboratorio.congelar(version, configs, usuario["email"], form.get("nota", ""))
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    exp_id = _crear_experimento(usuario, f"Protocolo {clave} · evaluación final", "prueba", configs, docs,
                                version, protocolo=clave)
    return RedirectResponse(f"/experimentos/{exp_id}", status_code=303)


# ── Recoleccion de la Gaceta ────────────────────────────────────────────────

_CACHE_CAT = {"hasta": 0.0, "items": []}


def inventario() -> list:
    """Inventario de la Gaceta (~10.900 resoluciones) con cache de 2 minutos por instancia."""
    import time
    if time.time() > _CACHE_CAT["hasta"]:
        _CACHE_CAT.update(items=datos.por_tipo("CAT"), hasta=time.time() + 120)
    return _CACHE_CAT["items"]


@app.get("/recoleccion", response_class=HTMLResponse)
def recoleccion(request: Request, usuario=Depends(admin), comprobar: int = 0):
    from collections import Counter
    cats = datos.por_tipo("CAT")
    por_cat_estado = Counter((c["categoria"], c["estado"]) for c in cats)
    categorias = sorted({c for c, _ in por_cat_estado})
    por_anio = Counter((c.get("anio"), c["categoria"]) for c in cats)
    anios = sorted({a for a, _ in por_anio if a}, reverse=True)
    errores = [c for c in cats if c["estado"] in ("error", "no_disponible")][:30]
    from . import recolector
    return pagina(request, "recoleccion.html", usuario, total=len(cats), categorias=categorias,
                  control=recolector.estado_recoleccion(), comprobada=bool(comprobar),
                  gaceta=_gaceta_responde() if comprobar else None,
                  por_cat_estado=por_cat_estado, por_anio=por_anio, anios=anios, errores=errores,
                  bytes_descargados=sum(int(c.get("bytes", 0)) for c in cats))


def _gaceta_responde() -> float | None:
    """Segundos que tarda la portada de la Gaceta, o None si no responde en 15 s."""
    import time
    import urllib.request
    inicio = time.perf_counter()
    try:
        urllib.request.urlopen("https://gaceta.ces.gob.ec/inicio.html", timeout=15).read(1024)
        return round(time.perf_counter() - inicio, 1)
    except Exception:
        return None


@app.post("/recoleccion/control")
def control_recoleccion(usuario=Depends(admin), accion: str = Form(...)):
    from . import recolector
    activa = accion == "reanudar"
    recolector.activar(activa, f"{'reanudada' if activa else 'pausada'} por {usuario['email']}")
    return RedirectResponse("/recoleccion", status_code=303)


@app.post("/recoleccion/inventario")
def lanzar_inventario(usuario=Depends(admin), tipo: str = Form("resoluciones"), consulta: str = Form("")):
    from . import recolector
    recolector.planificar_inventario(consulta, tipo)
    return RedirectResponse("/recoleccion", status_code=303)


@app.post("/recoleccion/descargar")
def lanzar_descarga(usuario=Depends(admin), categoria: str = Form("carrera"), limite: int = Form(0),
                    reintentar: str = Form(""), semilla: int = Form(42)):
    """Encola la descarga de la categoria elegida; con limite, una muestra aleatoria reproducible."""
    import random
    estados = {"listado", "error", "no_disponible"} if reintentar else {"listado"}
    pendientes = sorted(c["id"] for c in datos.por_tipo("CAT")
                        if c["categoria"] == categoria and c["estado"] in estados)
    if limite and limite < len(pendientes):
        pendientes = random.Random(semilla).sample(pendientes, limite)
    datos.encolar([{"tarea": "descarga", "cat": k} for k in pendientes], cola=cfg.COLA_RECOLECCION)
    return RedirectResponse("/recoleccion", status_code=303)


# ── Mi institucion ──────────────────────────────────────────────────────────

_TRAMITES_DESC = [("cierre", re.compile(r"cierre|cambio\s+de\s+estado|no\s+vigente|suspensi", re.I)),
                  ("ajuste sustantivo", re.compile(r"ajustes?\s+curricular", re.I)),
                  ("rediseño", re.compile(r"redise[ñn]o", re.I)),
                  ("no aprobación", re.compile(r"^\W*no\s+aprobar", re.I)),
                  ("creación", re.compile(r"creaci[oó]n|proyecto|aprobar\s+(la|las)\s+carrera", re.I))]
_CATEGORIAS_OFERTA = ("carrera", "programa", "cierre_o_estado", "no_aprobacion")


def _tramite(descripcion: str) -> str:
    return next((n for n, p in _TRAMITES_DESC if p.search(descripcion or "")), "otro")


def _clave_institucion(nombre: str) -> str:
    """Agrupa variantes: sin tildes ni mayusculas y sin la sigla final («...-ULVR», «... - PUCE»)."""
    sin_sigla = re.sub(r"\s*([-–—]\s*[A-ZÁÉÍÓÚÑ0-9]{2,}|\(\s*[A-ZÁÉÍÓÚÑ0-9]{2,}\s*\))\s*$", "", nombre.strip())
    return normalizar(sin_sigla) or ""


@app.get("/institucion", response_class=HTMLResponse)
def mi_institucion(request: Request, usuario=Depends(lector), q: str = "", fuente: str = "patron"):
    from collections import Counter, defaultdict
    from . import recolector

    cats = [dict(c) for c in inventario() if recolector.categoria(c["descripcion"]) in _CATEGORIAS_OFERTA]
    for c in cats:
        c["instituciones"] = recolector.instituciones(c["descripcion"])

    # Indice de instituciones: cada clave muestra su forma mas frecuente.
    formas, cuentas = defaultdict(Counter), Counter()
    for c in cats:
        for nombre in c["instituciones"]:
            k = _clave_institucion(nombre)
            formas[k][nombre] += 1
            cuentas[k] += 1
    indice = sorted(((formas[k].most_common(1)[0][0], n) for k, n in cuentas.items()), key=lambda x: -x[1])

    clave = _clave_institucion(q)
    filas, resumen = [], Counter()
    if clave:
        res = leer_fuente(fuente, usuario)
        for c in sorted(cats, key=lambda c: c.get("fecha") or "", reverse=True):
            if not any(clave in _clave_institucion(n) for n in c["instituciones"]):
                continue
            tramite = _tramite(c["descripcion"])
            registro = res.get(c.get("doc_id"))
            carreras = []
            if registro:
                alertas = extraccion.alertas(registro)
                for carrera, al in zip(registro.get("carreras", []), alertas):
                    propia = clave in (normalizar(carrera.get("institucion")) or "") or len(c["instituciones"]) == 1
                    if propia:
                        carreras.append({**carrera, "alertas": al})
                        resumen["con_alertas"] += any(a["estado"] == "alerta" for a in al)
            resumen[tramite] += 1
            resumen["procesadas"] += bool(registro)
            # En una resolucion compartida, el fragmento de la descripcion que nombra a esta institucion.
            fragmento = " · ".join(p.strip(" -") for p in c["descripcion"].split("|")[1:]
                                   if clave in (normalizar(p) or "")) if len(c["instituciones"]) > 1 else ""
            filas.append({"cat": c, "tramite": tramite, "carreras": carreras, "fragmento": fragmento,
                          "multiple": len(c["instituciones"]) > 1})

    return pagina(request, "institucion.html", usuario, q=q, indice=indice, filas=filas, resumen=resumen,
                  fuentes=fuentes_visibles(usuario), fuente=fuente, verificado=fuente == "patron")


# ── Fuentes de datos para consulta ──────────────────────────────────────────

def patron_visible() -> dict:
    """Patron adjudicado consultable: la particion de prueba solo despues de congelar un protocolo."""
    docs = {d["id"]: d for d in datos.documentos()}
    liberada = hay_protocolo()
    return {g["pk"][4:]: json.loads(g["registro"]) for g in datos.por_tipo("GOLD")
            if liberada or docs.get(g["pk"][4:], {}).get("particion") != "prueba"}


def fuentes_visibles(usuario: dict) -> list:
    """Fuentes del selector «Datos». Quien tiene anotaciones pendientes solo ve el patron."""
    fuentes = [("patron", "Verificado por el equipo (patrón adjudicado)")]
    if ciego(usuario):
        return fuentes
    for e in sorted(datos.por_tipo("EXP"), key=lambda e: e["creado"], reverse=True):
        for c in json.loads(e["configs"]):
            fuentes.append((f"{e['id']}|{c}", f"Extracción automática, sin revisión · {e['nombre']} · {cfg.describir(c)}"))
    return fuentes


def leer_fuente(fuente: str, usuario: dict) -> dict:
    """{doc_id: registro} de la fuente elegida."""
    if fuente == "patron":
        return patron_visible()
    exigir_vista(usuario)
    exp_id, _, config = fuente.partition("|")
    return {r["doc"]: sanear(r["registro"])[0] for r in datos.bajo(f"EXP#{exp_id}", f"RES#{config}#", "registro")}


# ── Oferta academica ────────────────────────────────────────────────────────

@app.get("/oferta", response_class=HTMLResponse)
def oferta(request: Request, usuario=Depends(lector), fuente: str = "patron"):
    """Carreras de la fuente elegida: el patron adjudicado o una configuracion de un experimento."""
    filas = []
    docs = {d["id"]: d for d in datos.documentos()}
    for doc_id, registro in leer_fuente(fuente, usuario).items():
        for c in registro.get("carreras", []):
            filas.append({"doc": doc_id, "resolucion": registro.get("codigo_resolucion"),
                          "fecha": registro.get("fecha"), "clase": docs.get(doc_id, {}).get("clase"), **c})
    return pagina(request, "oferta.html", usuario, filas=filas, fuentes=fuentes_visibles(usuario), fuente=fuente,
                  verificado=fuente == "patron")


handler = Mangum(app, lifespan="off")
