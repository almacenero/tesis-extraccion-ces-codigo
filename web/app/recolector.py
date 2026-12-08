"""
Recoleccion de la Gaceta Oficial del CES hacia S3, en dos fases.

  inventario  recorre un rango de paginas de resultados en UNA sesion y guarda
              los metadatos de cada fila (CAT#...), sin descargar PDF. Clasifica
              la resolucion por su descripcion: es el criterio del marco muestral.
  descarga    baja el PDF de una entrada del inventario a S3, extrae el texto,
              clasifica la calidad (comun/corpus.py) y crea el documento (DOC#)
              que la web ya sabe anotar y procesar.

El servidor admite un documento por sesion (ver gaceta_ces/README.md): cada
descarga abre su propia sesion. La concurrencia se limita en la fuente SQS a 2,
con pausas entre peticiones: es un servidor publico de una entidad del Estado.
"""

import hashlib
import json
import re
import tempfile
from pathlib import Path

from . import config as cfg
from . import datos

import corpus as manifiesto  # noqa: E402  (04_Experimentos/comun/corpus.py)
from esquema import normalizar  # noqa: E402
from gaceta_client import GacetaCES  # noqa: E402

PAUSA_S = 2.0
TIMEOUT_S = 120
MAX_INTENTOS = 5            # igual a max_receive_count de la cola en infra/pila.py
FALLOS_PARA_PAUSAR = 3      # fallos de red seguidos que pausan la recoleccion
PAGINAS_POR_LOTE = 40

# Criterio del marco muestral, aplicado a la descripcion de cada resolucion.
# El orden importa: la negacion, los cierres y la normativa se descartan antes
# de reconocer una aprobacion de carrera. Afinado sobre el inventario real
# (2026-10-24): sin esto, «Autorizar el cierre de carreras» o «Aprobar la Reforma
# al Reglamento de ... Carreras» entraban en el marco.
_TRAMITE = r"(creaci[oó]n|redise[ñn]o|ajustes?\s+curricular(?:es)?|proyectos?)"
CATEGORIAS = [
    ("no_aprobacion", re.compile(r"^\W*no\s+(aprobar|autorizar)", re.I)),
    ("cierre_o_estado", re.compile(r"^\W*(aprobar|autorizar)\b.{0,250}\b(cierre|cambio\s+de\s+estado|suspensi[oó]n|"
                                   r"no\s+vigente|extinci[oó]n)", re.I | re.S)),
    ("normativa", re.compile(r"^\W*(art[ií]culo\s+[úu]nico\.?-?\s*)?(aprobar|autorizar)\b.{0,40}\b(reformas?|reglamento|"
                             r"norma|instructivo|codificaci)", re.I | re.S)),
    ("carrera", re.compile(rf"^\W*(aprobar|autorizar)\b.{{0,250}}\b{_TRAMITE}\b.{{0,250}}\bcarreras?\b"
                           rf"|^\W*(aprobar|autorizar)\b.{{0,250}}\bcarreras?\b.{{0,250}}\b{_TRAMITE}"
                           r"|^\W*aprobar\s+(la|las)\s+carreras?\b", re.I | re.S)),
    ("programa", re.compile(r"^\W*(aprobar|autorizar)\b.{0,250}\bprogramas?\b", re.I | re.S)),
]
CODIGO_RE = re.compile(r"RPC-S[EO]-\d{1,2}-No\.\s?\d{1,4}-\d{4}")

# Nombres de institucion dentro de la descripcion. Una resolucion puede aprobar
# carreras de varias instituciones («presentados por varias instituciones: ...»).
_INSTITUCION_RE = re.compile(
    r"((?:Pontificia\s+)?(?:Universidad|Escuela\s+(?:Superior\s+)?Polit[eé]cnica|Escuela|[Il]nstituto|"
    r"Conservatorio|ITS|IST)\b[^|,.;:()]{2,110}?)"
    r"(?=\s*(?:[|,.;:()]|\s-\s|\s+cuya|\s+para\b|\s+a\s+ser|\s+por\s+cuanto|\s+conforme|"
    r"\s+de\s+acuerdo|\s+de\s+conformidad|\s+que\b|\s+mediante|\s+en\s+(?:su|la|el|modalidad)\b|$))", re.I)


def categoria(descripcion: str) -> str:
    for nombre, patron in CATEGORIAS:
        if patron.search(descripcion or ""):
            return nombre
    return "otra"


_GENERICOS = {"instituto superior tecnologico", "instituto tecnologico superior", "instituto superior",
              "instituto tecnologico", "escuela politecnica", "universidad", "instituto superior pedagogico"}


def instituciones(descripcion: str) -> list:
    nombres = []
    for m in _INSTITUCION_RE.finditer(descripcion or ""):
        n = re.sub(r"\s+", " ", m.group(1)).strip(" -")
        n = re.sub(r"^lnstituto", "Instituto", re.sub(r"[\"“”«»]", "", n)).strip()
        generico = normalizar(n) in _GENERICOS
        if len(n.split()) >= 2 and not generico and n.split()[0].lower() not in ("universidades", "institutos", "escuelas"):
            nombres.append(n)
    return list(dict.fromkeys(nombres))


def clave_catalogo(fila: dict) -> str:
    return hashlib.sha1(f"{fila['titulo']}|{fila['fecha']}|{fila['descripcion']}".encode()).hexdigest()[:16]


def sesion(consulta: str, tipo: str) -> GacetaCES:
    g = GacetaCES(pausa=PAUSA_S, timeout=TIMEOUT_S).abrir()
    g.buscar_avanzada(texto=consulta, tipo_doc=tipo)
    return g


def inventario(consulta: str, tipo: str, desde: int, hasta: int) -> int:
    g = sesion(consulta, tipo)
    nuevos = 0
    for pagina in range(desde, hasta):
        for fila in g.pagina(pagina):
            clave = clave_catalogo(fila)
            if datos.obtener(f"CAT#{clave}", "META") is not None:
                continue
            codigo = CODIGO_RE.search(fila["titulo"])
            datos.guardar({
                "pk": f"CAT#{clave}", "sk": "META", "tipo": "CAT", "id": clave, "creado": datos.ahora(),
                "titulo": fila["titulo"], "codigo": codigo.group(0) if codigo else None,
                "fecha": fila["fecha"].replace("/", "-"), "anio": fila["fecha"][:4],
                "descripcion": fila["descripcion"], "categoria": categoria(fila["descripcion"]),
                "consulta": consulta, "tipo_doc": tipo, "pagina": pagina, "fila": fila["indice_fila"] % 10,
                "estado": "listado"})
            nuevos += 1
    return nuevos


def _buscar_fila(g: GacetaCES, cat: dict) -> dict | None:
    """La fila del inventario, tolerando que la Gaceta haya desplazado los resultados."""
    for pagina in (cat["pagina"], cat["pagina"] + 1, cat["pagina"] - 1):
        if pagina < 0:
            continue
        for fila in g.pagina(pagina):
            if clave_catalogo(fila) == cat["id"]:
                return fila
    return None


def descarga(clave: str) -> str:
    cat = datos.obtener(f"CAT#{clave}", "META")
    if cat is None or cat["estado"] == "descargado":
        return "omitido"
    # Las resoluciones del piloto ya estan en el corpus: se enlazan, no se bajan de nuevo.
    if cat.get("codigo"):
        existente = next((d for d in datos.documentos() if d.get("codigo") == cat["codigo"]), None)
        if existente:
            cat.update(estado="descargado", doc_id=existente["id"])
            datos.guardar(cat)
            return "enlazado"

    g = sesion(cat["consulta"], cat["tipo_doc"])
    fila = _buscar_fila(g, cat)
    if fila is None:
        cat.update(estado="error", error="la fila ya no esta en la pagina esperada")
        datos.guardar(cat)
        return "error"
    with tempfile.TemporaryDirectory() as tmp:
        pdf = Path(tmp) / "doc.pdf"
        meta = g.descargar_pdf(fila, pdf)
        doc_id = f"ces_{meta['id_documento'] or clave}"
        definitivo = Path(tmp) / f"{doc_id}.pdf"
        pdf.rename(definitivo)
        senales = manifiesto.procesar(definitivo, Path(tmp))
        pdf_key, txt_key = f"corpus/pdf/{doc_id}.pdf", f"corpus/texto/{doc_id}.txt"
        datos.escribir_s3(pdf_key, definitivo.read_bytes(), "application/pdf")
        datos.escribir_s3(txt_key, (Path(tmp) / f"{doc_id}.txt").read_text(encoding="utf-8"))

    datos.guardar({
        "pk": f"DOC#{doc_id}", "sk": "META", "tipo": "DOC", "id": doc_id, "creado": datos.ahora(),
        "codigo": cat.get("codigo"), "fecha": cat["fecha"], "descripcion": cat["descripcion"],
        "categoria": cat["categoria"], "id_gaceta": meta["id_documento"], "origen": "recolector",
        "clase": senales["clase"], "confianza": senales["confianza"], "paginas": senales["paginas"],
        "sha256": senales["sha256"], "senales": json.dumps(senales),
        "pdf_key": pdf_key, "txt_key": txt_key})
    cat.update(estado="descargado", doc_id=doc_id, bytes=meta["bytes"])
    cat.pop("error", None)
    datos.guardar(cat)
    return "descargado"


# ── Interruptor: si la Gaceta deja de responder, la recoleccion se pausa sola ──

def _es_fallo_de_red(exc: Exception) -> bool:
    import requests
    return isinstance(exc, (requests.exceptions.Timeout, requests.exceptions.ConnectionError))


def estado_recoleccion() -> dict:
    return datos.obtener("CONFIG", "GACETA") or {"pk": "CONFIG", "sk": "GACETA", "tipo": "CONFIG",
                                                  "creado": datos.ahora(), "fallos_seguidos": 0}


def activar(activa: bool, motivo: str) -> None:
    """Activa o pausa el disparador SQS del recolector (la cola conserva los mensajes)."""
    import boto3
    cliente = boto3.client("lambda", region_name=cfg.REGION)
    funcion = cfg.FUNCION_RECOLECTOR
    for m in cliente.list_event_source_mappings(FunctionName=funcion)["EventSourceMappings"]:
        cliente.update_event_source_mapping(UUID=m["UUID"], Enabled=activa)
    e = estado_recoleccion()
    e.update(activa=activa, motivo=motivo, cambio=datos.ahora(), fallos_seguidos=0)
    datos.guardar(e)


def _registrar(exito: bool) -> None:
    e = estado_recoleccion()
    e["fallos_seguidos"] = 0 if exito else int(e.get("fallos_seguidos", 0)) + 1
    datos.guardar(e)
    if e["fallos_seguidos"] >= FALLOS_PARA_PAUSAR:
        activar(False, f"pausa automática: {e['fallos_seguidos']} fallos de red seguidos de la Gaceta")


def _gaceta_sana() -> bool:
    """La portada responde en menos de 8 s dos veces seguidas."""
    import time
    import requests
    for _ in range(2):
        inicio = time.perf_counter()
        try:
            requests.get("https://gaceta.ces.gob.ec/inicio.html", timeout=8).raise_for_status()
        except Exception:
            return False
        if time.perf_counter() - inicio > 8:
            return False
        time.sleep(5)
    return True


def vigilar() -> str:
    """Cada 30 min (EventBridge): reanuda si la pausa fue automatica y la Gaceta ya responde."""
    e = estado_recoleccion()
    if e.get("activa") is not False or not str(e.get("motivo", "")).startswith("pausa automática"):
        return "sin cambios"
    if _gaceta_sana():
        activar(True, "reanudada automáticamente: la Gaceta volvió a responder")
        return "reanudada"
    return "sigue en pausa"


def handler(event, context):
    if event.get("vigilar"):
        return {"vigilancia": vigilar()}
    fallidos = []
    for r in event.get("Records", []):
        m = json.loads(r["body"])
        intento = int(r.get("attributes", {}).get("ApproximateReceiveCount", 1))
        try:
            if m["tarea"] == "inventario":
                inventario(m["consulta"], m["tipo"], m["desde"], m["hasta"])
            else:
                descarga(m["cat"])
            _registrar(exito=True)
        except Exception as exc:
            red = _es_fallo_de_red(exc)
            if red:
                _registrar(exito=False)
            # Solo se marca el documento al agotar los reintentos: antes es un fallo pasajero.
            if m.get("tarea") == "descarga" and intento >= MAX_INTENTOS:
                cat = datos.obtener(f"CAT#{m['cat']}", "META")
                if cat:
                    no_disponible = "Documento PDF no encontrado" in str(exc)
                    cat.update(estado="no_disponible" if no_disponible else "error",
                               error=f"{type(exc).__name__}: {str(exc)[:200]}")
                    datos.guardar(cat)
            fallidos.append({"itemIdentifier": r["messageId"]})
    return {"batchItemFailures": fallidos}


def planificar_inventario(consulta: str, tipo: str) -> int:
    """Abre una sesion para conocer el total y encola los lotes de paginas."""
    total = sesion(consulta, tipo).total
    paginas = (total + 9) // 10
    datos.encolar([{"tarea": "inventario", "consulta": consulta, "tipo": tipo, "desde": p,
                    "hasta": min(p + PAGINAS_POR_LOTE, paginas)}
                   for p in range(0, paginas, PAGINAS_POR_LOTE)], cola=cfg.COLA_RECOLECCION)
    return total
