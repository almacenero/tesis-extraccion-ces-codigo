#!/usr/bin/env python3
"""
Cliente no oficial para la Gaceta Oficial del CES (https://gaceta.ces.gob.ec/).

El sitio NO expone una API REST: es una aplicacion JSF/PrimeFaces con estado de
sesion (JSESSIONID + ViewState). Este cliente replica el mismo dialogo HTTP que
hace el navegador, por lo que funciona como una "API" de facto.

Flujo:
  1. GET  /inicio.html                -> JSESSIONID + ViewState
  2. POST ajax  (activa la seccion "Gaceta Oficial CES")
  3. POST ajax  linkBusquedaSimple    -> tabla de resultados (10 por pagina)
  4. POST ajax  paginacion            -> resto de paginas
  5. POST form  tablaResultados:N:... -> 302 a /inicio.html?id_documento=NNN
  6. GET  /documento_oficial.pdf      -> el PDF del documento "actual" de la sesion

Requiere: pip install requests
"""

import html
import re
import sys
import time
from pathlib import Path
from urllib.parse import urljoin

import requests

BASE = "https://gaceta.ces.gob.ec/"
INICIO = urljoin(BASE, "inicio.html")
PDF_URL = urljoin(BASE, "documento_oficial.pdf")
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36")

VIEWSTATE_RE = re.compile(r'name="jakarta\.faces\.ViewState"[^>]*value="([^"]+)"')
VIEWSTATE_AJAX_RE = re.compile(
    r'<update id="j_id1:jakarta\.faces\.ViewState:0"><!\[CDATA\[(.*?)\]\]></update>', re.S)
ROW_RE = re.compile(r'<tr data-ri="(\d+)".*?</tr>', re.S)
CELL_RE = re.compile(r'<td[^>]*>(.*?)</td>', re.S)
ROWCOUNT_RE = re.compile(r"rowCount:(\d+)")
IDDOC_RE = re.compile(r"id_documento=(\d+)")
DIALOGPDF_RE = re.compile(
    r'PrimeFaces\.ab\(\{s:"(j_idt\d+)",f:"rfm",u:"panelResultados,dialogPDF"')


def _texto(fragmento_html: str) -> str:
    """Convierte un fragmento HTML de celda en texto plano."""
    txt = re.sub(r"<br\s*/?>", " | ", fragmento_html)
    txt = re.sub(r"<[^>]+>", "", txt)
    return html.unescape(txt).strip()


class GacetaCES:
    def __init__(self, timeout: int = 60, pausa: float = 0.4):
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA, "Accept-Language": "es-EC,es;q=0.9"})
        self.timeout = timeout
        self.pausa = pausa
        self.viewstate = None
        self.ultima_consulta = ""
        self.total = 0
        self._avanzada_abierta = False
        self._ultima_tabla = None

    # ---------------------------------------------------------------- interno
    def _guardar_viewstate(self, texto: str) -> None:
        m = VIEWSTATE_AJAX_RE.search(texto) or VIEWSTATE_RE.search(texto)
        if m:
            self.viewstate = m.group(1).strip()

    def _post_ajax(self, extra: dict) -> str:
        data = {"rfm": "rfm", "jakarta.faces.partial.ajax": "true",
                "jakarta.faces.ViewState": self.viewstate}
        data.update(extra)
        r = self.s.post(INICIO, data=data, timeout=self.timeout,
                        headers={"Faces-Request": "partial/ajax",
                                 "X-Requested-With": "XMLHttpRequest"})
        r.raise_for_status()
        self._guardar_viewstate(r.text)
        time.sleep(self.pausa)
        return r.text

    # ---------------------------------------------------------------- publico
    def abrir(self) -> "GacetaCES":
        """Inicia la sesion y activa la seccion 'Gaceta Oficial CES'."""
        r = self.s.get(INICIO, timeout=self.timeout)
        r.raise_for_status()
        self._guardar_viewstate(r.text)
        if not self.viewstate:
            raise RuntimeError("No se pudo obtener el ViewState inicial")
        # Selecciona la pestana "Gaceta Oficial CES" (id autogenerado por JSF).
        m = re.search(r'id="(j_idt\d+)"[^>]*onclick="[^"]*Gaceta', r.text)
        fuente = m.group(1) if m else "j_idt52"
        self._post_ajax({
            "jakarta.faces.source": fuente,
            "jakarta.faces.partial.execute": fuente,
            "jakarta.faces.partial.render":
                "panAvanzado panAvanzadoUno accionesIniciales accionesInicialesTitulo",
            "jakarta.faces.behavior.event": "click",
            "jakarta.faces.partial.event": "click",
        })
        return self

    def buscar(self, texto: str) -> int:
        """Ejecuta la busqueda simple. Devuelve el total de documentos."""
        self.ultima_consulta = texto
        resp = self._post_ajax({
            "jakarta.faces.source": "linkBusquedaSimple",
            "jakarta.faces.partial.execute": "@all",
            "jakarta.faces.partial.render": "panelResultados",
            "linkBusquedaSimple": "linkBusquedaSimple",
            "txtPalabraClave": texto,
        })
        self._ultima_tabla = resp
        m = ROWCOUNT_RE.search(resp)
        self.total = int(m.group(1)) if m else 0
        return self.total

    # Tipos documentales del buscador avanzado (inTipDoc_input).
    TIPOS_DOC = {
        "todos": "-1", "actas": "0", "acuerdos": "1", "estatutos": "2",
        "fe_de_erratas": "3", "fichas_descriptivas": "4", "guias": "5",
        "informes": "6", "instructivo": "7", "memorando": "8", "normas": "9",
        "razon": "10", "reglamentos": "11", "resoluciones": "12",
    }

    def buscar_avanzada(self, texto: str = "", tipo_doc: str = "todos",
                        tipo_sesion: str = "", institucion: str = "",
                        num_sesion: str = "") -> int:
        """Busqueda avanzada. tipo_doc: una clave de TIPOS_DOC.

        tipo_sesion: "", "Ordinaria" o "Extraordinaria".
        Devuelve el total de documentos encontrados.
        """
        self.ultima_consulta = texto
        # 1) abrir el panel de busqueda avanzada (solo la primera vez: el
        #    disparador es un toggle y volver a pulsarlo lo cerraria)
        if not self._avanzada_abierta:
            self._avanzada_abierta = True
            self._post_ajax({
                "jakarta.faces.source": "j_idt66",
                "jakarta.faces.partial.execute": "j_idt66",
                "jakarta.faces.partial.render":
                "contenedorAvanzado contenedorBusqueda panAvanzado panAvanzadoUno",
                "jakarta.faces.behavior.event": "click",
                "jakarta.faces.partial.event": "click",
            })
        # 2) lanzar la busqueda
        resp = self._post_ajax({
            "jakarta.faces.source": "linkBusquedaAVA",
            "jakarta.faces.partial.execute": "@all",
            "jakarta.faces.partial.render": "panelResultados messages",
            "linkBusquedaAVA": "linkBusquedaAVA",
            "txtPalabraClave": texto,
            "tipSes_input": tipo_sesion,
            "inTipDoc_input": self.TIPOS_DOC.get(tipo_doc, tipo_doc),
            "inTipDoc_focus": "",
            "inEstDoc_input": "fechaTotal",
            "inINsti": institucion,
            "j_idt104": num_sesion,
            "j_idt187_active": "100",
        })
        self._ultima_tabla = resp
        m = ROWCOUNT_RE.search(resp)
        self.total = int(m.group(1)) if m else 0
        return self.total

    def _parsear_filas(self, texto: str) -> list:
        i = texto.find('id="tablaResultados_data"')
        if i < 0:
            # En modo paginacion el servidor devuelve solo las filas.
            i = texto.find('<update id="tablaResultados">')
            if i < 0:
                return []
        bloque = texto[i:]
        filas = []
        for m in ROW_RE.finditer(bloque):
            celdas = CELL_RE.findall(m.group(0))
            if len(celdas) < 3:
                continue
            filas.append({
                "indice_fila": int(m.group(1)),
                "titulo": _texto(celdas[0]),
                "fecha": _texto(celdas[1]),
                "descripcion": _texto(celdas[2]),
                "boton_pdf": f"tablaResultados:{m.group(1)}:j_idt132",
            })
        return filas

    def pagina(self, numero: int = 0, filas_por_pagina: int = 10) -> list:
        """Devuelve una pagina de resultados (0-indexada)."""
        if numero == 0 and getattr(self, "_ultima_tabla", None):
            texto, self._ultima_tabla = self._ultima_tabla, None
        else:
            texto = self._post_ajax({
                "jakarta.faces.source": "tablaResultados",
                "jakarta.faces.partial.execute": "tablaResultados",
                "jakarta.faces.partial.render": "tablaResultados",
                "tablaResultados_pagination": "true",
                "tablaResultados_first": str(numero * filas_por_pagina),
                "tablaResultados_rows": str(filas_por_pagina),
                "tablaResultados_skipChildren": "true",
                "tablaResultados_encodeFeature": "true",
                "txtPalabraClave": self.ultima_consulta,
            })
        return self._parsear_filas(texto)

    def descargar_pdf(self, fila: dict, destino: Path) -> dict:
        """Abre el documento de la fila y guarda su PDF. Devuelve metadatos."""
        # POST no-ajax: el servidor responde 302 -> /inicio.html?id_documento=NNN
        data = {"rfm": "rfm", "txtPalabraClave": self.ultima_consulta,
                "jakarta.faces.ViewState": self.viewstate,
                fila["boton_pdf"]: fila["boton_pdf"]}
        r = self.s.post(INICIO, data=data, timeout=self.timeout, allow_redirects=True,
                        headers={"Referer": INICIO})
        r.raise_for_status()
        self._guardar_viewstate(r.text)
        m = IDDOC_RE.search(r.url) or IDDOC_RE.search(r.text)
        id_doc = m.group(1) if m else None

        # La pagina redirigida dispara sola un segundo AJAX que es el que
        # realmente carga el PDF en la sesion. Sin este paso el servlet
        # responde "Documento PDF no encontrado".
        m2 = DIALOGPDF_RE.search(r.text)
        if not m2:
            raise RuntimeError("No se encontro el disparador de carga del PDF")
        fuente = m2.group(1)
        self._post_ajax({
            "jakarta.faces.source": fuente,
            "jakarta.faces.partial.execute": "@all",
            "jakarta.faces.partial.render": "panelResultados dialogPDF",
            fuente: fuente,
            "txtPalabraClave": self.ultima_consulta,
            "j_idt187_active": "100",
        })

        p = self.s.get(PDF_URL, timeout=self.timeout)
        p.raise_for_status()
        if not p.content.startswith(b"%PDF"):
            raise RuntimeError(f"El servidor no devolvio un PDF: {p.text[:120]!r}")
        destino = Path(destino)
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(p.content)
        time.sleep(self.pausa)
        return {"id_documento": id_doc, "bytes": len(p.content), "ruta": str(destino)}


def _cli() -> None:
    import argparse
    ap = argparse.ArgumentParser(description="Descarga documentos de la Gaceta Oficial del CES")
    ap.add_argument("texto", nargs="?", default="", help="texto a buscar")
    ap.add_argument("-t", "--tipo", default=None,
                    help="tipo documental: " + ", ".join(GacetaCES.TIPOS_DOC))
    ap.add_argument("-n", "--max", type=int, default=10, help="maximo de PDFs a descargar")
    ap.add_argument("-o", "--salida", default="descargas", help="carpeta destino")
    ap.add_argument("--solo-listar", action="store_true", help="no descargar, solo listar")
    a = ap.parse_args()

    g = GacetaCES().abrir()
    if a.tipo:
        total = g.buscar_avanzada(texto=a.texto, tipo_doc=a.tipo)
    else:
        total = g.buscar(a.texto)
    print(f'Consulta: texto={a.texto!r} tipo={a.tipo or "todos"} -> {total} documentos\n')

    salida = Path(a.salida)
    descargados = 0
    pagina = 0
    while descargados < a.max and pagina * 10 < total:
        filas = g.pagina(pagina)
        if not filas:
            break
        for f in filas:
            if descargados >= a.max:
                break
            print(f"[{f['indice_fila']:>5}] {f['fecha']}  {f['titulo'][:70]}")
            if not a.solo_listar:
                try:
                    info = g.descargar_pdf(f, salida / f"{f['indice_fila']:06d}.pdf")
                    print(f"         -> {info['ruta']}  ({info['bytes']:,} bytes, "
                          f"id_documento={info['id_documento']})")
                except Exception as e:
                    print(f"         -> ERROR: {e}")
            descargados += 1
        pagina += 1


if __name__ == "__main__":
    _cli()
