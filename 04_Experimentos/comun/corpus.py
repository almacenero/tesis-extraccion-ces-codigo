#!/usr/bin/env python3
"""
Construye el manifiesto del corpus y extrae el texto de los PDFs.

El manifiesto es lo que se versiona en git: identifica cada documento por su
sha256, de modo que el corpus es verificable y reconstruible sin guardar los
PDFs en el repositorio. Ver 03_Datos/README.md.

Ademas clasifica cada documento como 'digital' o 'escaneado', que es la variable
experimental del trabajo (efecto de la calidad del texto de entrada sobre la
extraccion). La clasificacion es heuristica y debe validarse a mano sobre una
muestra antes de usarla en el analisis: por eso el manifiesto guarda tambien las
senales crudas que la sustentan, no solo la etiqueta.

Uso:
    python3 corpus.py 03_Datos/crudos --texto 03_Datos/texto \
                      --manifiesto 03_Datos/manifiesto/corpus.csv

Requiere poppler (pdftotext, pdfinfo, pdfimages), ya presente via Homebrew.
"""

import argparse
import csv
import hashlib
import re
import subprocess
import sys
from pathlib import Path

CAMPOS = [
    "archivo", "sha256", "bytes", "paginas",
    "caracteres_texto", "car_por_pagina",
    "imagenes", "img_por_pagina", "cobertura_imagen",
    "ratio_sospechoso", "canonicos_hallados", "canonicos_por_pagina",
    "clase", "confianza",
]

# Secuencias que la OCR produce y el espanol no: consonante+dieresis, letras
# sueltas dentro de palabra, 'ñ' donde deberia ir 'fi', digitos intercalados.
SOSPECHOSO_RE = re.compile(
    r"[a-zA-ZáéíóúñÁÉÍÓÚÑ]*(?:[üÜ][^aeiouAEIOU]|[a-záéíóú]\d|\d[a-záéíóú]|ñ[cfg]|[a-z]ñ[aeiou][a-z])"
    r"[a-zA-ZáéíóúñÁÉÍÓÚÑ]*"
)
PALABRA_RE = re.compile(r"[a-zA-ZáéíóúüñÁÉÍÓÚÜÑ]{3,}")

# Senal especifica del dominio: estas formulas se repiten en toda resolucion del
# CES. Si el texto es limpio aparecen literales; si viene de un escaneo salen
# mutiladas ("Conselo", "Eouceclór", "artfculo"). Es mas fiable que un patron
# generico de OCR porque compara contra lo que el documento *debe* decir.
CANONICOS = [
    "Consejo de Educación Superior",
    "Educación Superior",
    "Reglamento de Régimen Académico",
    "Considerando",
    "RESUELVE",
    "Constitución de la República del Ecuador",
    "artículo",
    "Notifíquese",
]


def senal_canonica(texto: str, paginas: int) -> tuple:
    """(fraccion de formulas halladas, apariciones por pagina).

    Un documento limpio de N paginas repite estas formulas muchas veces. Una
    fraccion baja, o una densidad muy por debajo de lo esperado, delata OCR.
    """
    bajo = texto.lower()
    hallados = sum(1 for c in CANONICOS if c.lower() in bajo)
    total = sum(bajo.count(c.lower()) for c in CANONICOS)
    return (round(hallados / len(CANONICOS), 3),
            round(total / paginas, 2) if paginas else 0.0)


def _ejecutar(cmd: list) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=120).stdout
    except (subprocess.TimeoutExpired, OSError):
        return ""


def paginas_de(pdf: Path) -> int:
    m = re.search(r"^Pages:\s+(\d+)", _ejecutar(["pdfinfo", str(pdf)]), re.M)
    return int(m.group(1)) if m else 0


def texto_de(pdf: Path) -> str:
    return _ejecutar(["pdftotext", "-layout", str(pdf), "-"])


def imagenes_de(pdf: Path, paginas: int) -> tuple:
    """Devuelve (n_imagenes, cobertura_media_por_pagina).

    Un PDF escaneado tiene tipicamente una imagen que ocupa la pagina entera;
    uno digital tiene pocas imagenes pequenas (logos, sellos) o ninguna.
    """
    salida = _ejecutar(["pdfimages", "-list", str(pdf)])
    lineas = [l for l in salida.splitlines()[2:] if l.strip()]
    if not lineas or not paginas:
        return 0, 0.0
    grandes = 0
    for l in lineas:
        partes = l.split()
        if len(partes) < 5:
            continue
        try:
            ancho, alto = int(partes[3]), int(partes[4])
        except ValueError:
            continue
        # Una imagen de mas de 1000x1000 px en A4 es, casi siempre, un escaneo.
        if ancho >= 1000 and alto >= 1000:
            grandes += 1
    return len(lineas), round(grandes / paginas, 3)


def ratio_sospechoso(texto: str) -> float:
    """Proporcion de palabras con patrones tipicos de error de OCR."""
    palabras = PALABRA_RE.findall(texto)
    if len(palabras) < 50:
        return 0.0
    malas = sum(1 for p in palabras if SOSPECHOSO_RE.fullmatch(p))
    return round(malas / len(palabras), 5)


def clasificar(cobertura: float, ratio: float, car_por_pagina: float,
               can_frac: float, can_dens: float) -> tuple:
    """Etiqueta heuristica + confianza. Validar a mano sobre una muestra."""
    senales = 0
    if cobertura >= 0.8:
        senales += 2
    elif cobertura >= 0.4:
        senales += 1
    if ratio >= 0.010:
        senales += 2
    elif ratio >= 0.004:
        senales += 1
    if car_por_pagina < 800:
        senales += 1
    # Formulas del CES mutiladas: la senal mas especifica del dominio.
    # Discrimina la *densidad*, no la presencia: casi todo documento contiene
    # alguna formula intacta, pero uno limpio las repite mucho mas a menudo.
    if can_frac < 0.60:
        senales += 2
    elif can_dens < 3.0:
        senales += 1

    if senales >= 3:
        return "escaneado", "alta" if senales >= 4 else "media"
    if senales == 0:
        return "digital", "alta"
    return "digital" if senales == 1 else "dudoso", "baja"


def procesar(pdf: Path, dir_texto: Path | None) -> dict:
    datos = pdf.read_bytes()
    paginas = paginas_de(pdf)
    texto = texto_de(pdf)
    n_img, cobertura = imagenes_de(pdf, paginas)
    ratio = ratio_sospechoso(texto)
    can_frac, can_dens = senal_canonica(texto, paginas)
    cpp = round(len(texto) / paginas, 1) if paginas else 0.0
    clase, confianza = clasificar(cobertura, ratio, cpp, can_frac, can_dens)

    if dir_texto is not None:
        dir_texto.mkdir(parents=True, exist_ok=True)
        (dir_texto / f"{pdf.stem}.txt").write_text(texto, encoding="utf-8")

    return {
        "archivo": pdf.name,
        "sha256": hashlib.sha256(datos).hexdigest(),
        "bytes": len(datos),
        "paginas": paginas,
        "caracteres_texto": len(texto),
        "car_por_pagina": cpp,
        "imagenes": n_img,
        "img_por_pagina": round(n_img / paginas, 2) if paginas else 0.0,
        "cobertura_imagen": cobertura,
        "ratio_sospechoso": ratio,
        "canonicos_hallados": can_frac,
        "canonicos_por_pagina": can_dens,
        "clase": clase,
        "confianza": confianza,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("origen", help="carpeta con los PDFs")
    ap.add_argument("--texto", default=None, help="carpeta donde volcar el texto extraido")
    ap.add_argument("--manifiesto", default="03_Datos/manifiesto/corpus.csv")
    args = ap.parse_args()

    origen = Path(args.origen)
    pdfs = sorted(origen.glob("*.pdf"))
    if not pdfs:
        print(f"No hay PDFs en {origen}", file=sys.stderr)
        return 1

    dir_texto = Path(args.texto) if args.texto else None
    filas = []
    for i, pdf in enumerate(pdfs, 1):
        fila = procesar(pdf, dir_texto)
        filas.append(fila)
        print(f"[{i:>5}/{len(pdfs)}] {fila['archivo']:<24} "
              f"{fila['paginas']:>3}p  {fila['bytes']/1e6:>6.2f}MB  "
              f"cob={fila['cobertura_imagen']:<5} ocr={fila['ratio_sospechoso']:<7} "
              f"can={fila['canonicos_hallados']:<5}/{fila['canonicos_por_pagina']:<6} "
              f"-> {fila['clase']} ({fila['confianza']})", flush=True)

    destino = Path(args.manifiesto)
    destino.parent.mkdir(parents=True, exist_ok=True)
    with destino.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=CAMPOS)
        w.writeheader()
        w.writerows(filas)

    escaneados = sum(1 for f in filas if f["clase"] == "escaneado")
    dudosos = sum(1 for f in filas if f["clase"] == "dudoso")
    print(f"\nManifiesto: {destino}")
    print(f"  {len(filas)} documentos · {sum(f['bytes'] for f in filas)/1e9:.2f} GB")
    print(f"  digital: {len(filas)-escaneados-dudosos} · escaneado: {escaneados} · dudoso: {dudosos}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
