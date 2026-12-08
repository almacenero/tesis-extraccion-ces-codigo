#!/usr/bin/env python3
"""
Subconjunto de control con degradacion sintetica (seccion 1.6 y Cap. 3).

Toma los documentos DIGITALES de la particion de prueba, los rasteriza, los
degrada como un escaneo de mala calidad y les pasa OCR. Cada gemelo degradado
queda como un documento propio (particion «control») que comparte el patron de
referencia de su original: el contenido es identico y la unica diferencia es la
calidad del texto de entrada. Asi se separa el efecto de la calidad del efecto
del periodo de emision (los escaneados reales son de 2013-2020).

Degradacion (fija y reproducible): 300 ppp -> 45 ppp -> 300 ppp, desenfoque
gaussiano 1,45, ruido gaussiano, rotacion de 0,6 grados y JPEG de calidad 10.
OCR: Tesseract en espanol. Se ejecuta en local (requiere poppler, ImageMagick
y tesseract con el idioma spa).

Uso (desde web/, con TABLA y BUCKET exportadas):
    .venv/bin/python scripts/generar_control.py            # todos los digitales de prueba
    .venv/bin/python scripts/generar_control.py --limite 3 # prueba rapida
"""

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import datos  # noqa: E402

# Intensidad calibrada para acercarse a las senales del estrato degradado real
# (mediana: 88 % de formulas del CES intactas y 1,4 % de palabras con patrones de
# error de OCR). Mas suave, Tesseract recupera el texto casi perfecto; mas fuerte,
# lo vuelve ilegible. Se reportan las senales del subconjunto en el Cap. 4.
DEGRADACION = ["-seed", "42", "-resize", "15%", "-resize", "667%", "-blur", "0x1.45", "-attenuate", "1.3",
               "+noise", "Gaussian", "-rotate", "0.6", "-background", "white", "-flatten",
               "-quality", "10"]


def degradar_y_ocr(pdf: Path, tmp: Path) -> str:
    subprocess.run(["pdftoppm", "-r", "300", "-gray", "-png", str(pdf), str(tmp / "p")], check=True)
    paginas = []
    for png in sorted(tmp.glob("p-*.png")):
        jpg = png.with_suffix(".jpg")
        subprocess.run(["magick", str(png), *DEGRADACION, str(jpg)], check=True)
        salida = subprocess.run(["tesseract", str(jpg), "-", "-l", "spa", "--psm", "6"],
                                capture_output=True, text=True, check=True).stdout
        paginas.append(salida)
    return "\f".join(paginas)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limite", type=int, default=0)
    args = ap.parse_args()

    origenes = sorted((d for d in datos.documentos()
                       if d.get("particion") == "prueba" and d.get("estrato") == "digital"),
                      key=lambda d: d.get("orden", 0))
    if args.limite:
        origenes = origenes[:args.limite]
    hechos = 0
    for d in origenes:
        control_id = f"{d['id']}__control"
        if datos.documento(control_id):
            continue
        with tempfile.TemporaryDirectory() as t:
            tmp = Path(t)
            pdf = tmp / "doc.pdf"
            datos.descargar_s3(d["pdf_key"], str(pdf))
            texto = degradar_y_ocr(pdf, tmp)
        txt_key = f"corpus/control/{control_id}.txt"
        datos.escribir_s3(txt_key, texto)
        datos.guardar({
            "pk": f"DOC#{control_id}", "sk": "META", "tipo": "DOC", "id": control_id, "creado": datos.ahora(),
            "codigo": d.get("codigo"), "fecha": d.get("fecha"), "descripcion": d.get("descripcion"),
            "categoria": "control", "clase": "sintetico", "particion": "control",
            "estrato": "control_sintetico", "control_de": d["id"], "orden": d.get("orden"),
            "paginas": d.get("paginas"), "pdf_key": d["pdf_key"], "txt_key": txt_key,
            "degradacion": " ".join(DEGRADACION) + " | tesseract -l spa --psm 6"})
        hechos += 1
        print(f"{hechos:3d} {control_id} ({len(texto)} caracteres)", flush=True)
    print(f"{hechos} gemelos degradados generados")
    return 0


if __name__ == "__main__":
    sys.exit(main())
