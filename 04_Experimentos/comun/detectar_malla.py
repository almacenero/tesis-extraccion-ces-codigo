#!/usr/bin/env python3
"""
Mide que proporcion de resoluciones del CES incluye el ANEXO con la malla
curricular a nivel de asignatura.

Es la medicion de la que depende la capa de aplicacion del trabajo (verificar
silabos contra la malla oficial). Si la proporcion es baja, esa capa hay que
replantearla; si es alta, la cadena resolucion -> malla -> silabo es viable.

No decide con una sola pista: combina la cabecera del anexo, el vocabulario de
la tabla y el recuento de filas que *parecen* asignaturas, y reporta las tres
por separado para que la clasificacion se pueda auditar.

Uso:
    python3 detectar_malla.py 03_Datos/texto --salida 03_Datos/manifiesto/malla.csv
"""

import argparse
import csv
import re
import sys
from pathlib import Path

CAMPOS = ["archivo", "cabecera_anexo", "vocabulario", "filas_asignatura",
          "asignaturas_unicas", "niveles", "solo_cd", "clase"]

# Cabecera del anexo. Tolerante al ruido de OCR: separadores flexibles entre
# palabras y clases de caracteres para las vocales que la OCR suele romper.
CABECERA_RE = re.compile(r"M\s*A\s*L\s*L\s*A\s+C\s*U\s*R\s*R\s*I\s*C\s*U\s*L\s*A\s*R", re.I)
ANEXO_RE = re.compile(r"\bANEXO\s*[L1I]\b", re.I)

# Vocabulario propio de la tabla de la malla.
VOCABULARIO = [
    "COMPONENTES DE APRENDIZAJE", "PRERREQUISITO", "CORREQUISITO",
    "APRENDIZAJE AUTÓNOMO", "APRENDIZAJE AUTONOMO", "ASISTIDO POR",
    "TOTAL HORAS", "SUBTOTAL", "UNIDAD", "OBSERVACIONES",
]

# Fila de asignatura: num | codigo alfanumerico | nombre | varias cifras de horas.
# p. ej.  "  1   TURL1101  GEOGRAFÍA   64   32   64   160   MATRICULA"
FILA_RE = re.compile(
    r"^\s*\d{1,3}\s+"                       # numero de orden
    r"([A-ZÁÉÍÓÚÑ]{2,6}\s?\d{3,5})\s+"      # codigo (TURL1101)
    r"([A-ZÁÉÍÓÚÑ][^\d\n]{3,60}?)\s+"       # nombre de la asignatura
    r"(\d{1,3}(?:\s+\d{1,3}){1,4})\s*",     # 2 a 5 columnas de horas
    re.M,
)
NIVEL_RE = re.compile(r"\bNIVEL\s+\d{1,2}\b", re.I)
# La malla pudo quedar fuera del PDF, solo en el disco adjunto.
SOLO_CD_RE = re.compile(r"CD\s+ad[ij]unto", re.I)


def analizar(texto: str) -> dict:
    cabecera = bool(CABECERA_RE.search(texto)) or bool(ANEXO_RE.search(texto))
    vocab = sum(1 for v in VOCABULARIO if v.lower() in texto.lower())
    filas = FILA_RE.findall(texto)
    codigos = {c.replace(" ", "") for c, _, _ in filas}
    niveles = len(set(NIVEL_RE.findall(texto)))

    # Tres senales independientes; se exige coincidencia de al menos dos.
    fuertes = sum([cabecera, vocab >= 3, len(codigos) >= 10])
    if fuertes >= 2 and len(codigos) >= 10:
        clase = "malla_completa"
    elif fuertes >= 2:
        clase = "malla_parcial"
    elif cabecera or vocab >= 3:
        clase = "menciona_sin_tabla"
    else:
        clase = "sin_malla"

    return {
        "cabecera_anexo": int(cabecera),
        "vocabulario": vocab,
        "filas_asignatura": len(filas),
        "asignaturas_unicas": len(codigos),
        "niveles": niveles,
        "solo_cd": int(bool(SOLO_CD_RE.search(texto))),
        "clase": clase,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("origen", help="carpeta con los .txt extraidos")
    ap.add_argument("--salida", default="03_Datos/manifiesto/malla.csv")
    args = ap.parse_args()

    archivos = sorted(Path(args.origen).glob("*.txt"))
    if not archivos:
        print(f"No hay .txt en {args.origen}", file=sys.stderr)
        return 1

    filas = []
    for t in archivos:
        r = analizar(t.read_text(encoding="utf-8", errors="replace"))
        r["archivo"] = t.name
        filas.append(r)

    destino = Path(args.salida)
    destino.parent.mkdir(parents=True, exist_ok=True)
    with destino.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=CAMPOS)
        w.writeheader()
        w.writerows(filas)

    n = len(filas)
    print(f"{n} documentos analizados\n")
    for clase in ["malla_completa", "malla_parcial", "menciona_sin_tabla", "sin_malla"]:
        c = sum(1 for f in filas if f["clase"] == clase)
        print(f"  {clase:<20} {c:>4}  ({c / n:>5.1%})")

    completas = [f for f in filas if f["clase"] == "malla_completa"]
    if completas:
        asigs = sorted(f["asignaturas_unicas"] for f in completas)
        print(f"\nAsignaturas por malla completa: "
              f"min={asigs[0]}  mediana={asigs[len(asigs) // 2]}  max={asigs[-1]}")
        print(f"Total de asignaturas extraibles: {sum(asigs)}")
    solo_cd = sum(f["solo_cd"] for f in filas)
    if solo_cd:
        print(f"\nMencionan 'CD adjunto': {solo_cd} ({solo_cd / n:.1%}) "
              f"— revisar si en esos la malla quedo fuera del PDF")
    print(f"\nDetalle: {destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
