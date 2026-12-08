#!/usr/bin/env python3
"""
Carga el corpus local (03_Datos) en la aplicacion desplegada: sube cada PDF y su
texto a S3 y crea el documento en DynamoDB con los metadatos del manifiesto.

No toca anotaciones ni marcas del patron de documentos ya cargados: se puede
volver a ejecutar tras descargar mas resoluciones.

Uso (desde la raiz del repositorio):
    web/.venv/bin/python web/scripts/cargar_corpus.py --salidas infra/salidas.json
"""

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import boto3

RAIZ = Path(__file__).resolve().parents[2]
DATOS = RAIZ / "03_Datos"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--salidas", default=str(RAIZ / "infra" / "salidas.json"))
    ap.add_argument("--solo-metadatos", action="store_true", help="no vuelve a subir PDF ni texto")
    args = ap.parse_args()

    salidas = json.loads(Path(args.salidas).read_text())["TesisCes"]
    s3 = boto3.client("s3", region_name="us-east-1")
    tabla = boto3.resource("dynamodb", region_name="us-east-1").Table(salidas["TablaNombre"])
    bucket = salidas["Bucket"]

    with (DATOS / "manifiesto" / "descargas.csv").open(encoding="utf-8") as f:
        descargas = {Path(r["archivo"]).stem: r for r in csv.DictReader(f) if r.get("archivo")}
    with (DATOS / "manifiesto" / "corpus.csv").open(encoding="utf-8") as f:
        manifiesto = list(csv.DictReader(f))

    ahora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    cargados = 0
    for fila in manifiesto:
        doc_id = Path(fila["archivo"]).stem
        pdf, txt = DATOS / "crudos" / fila["archivo"], DATOS / "texto" / f"{doc_id}.txt"
        if not pdf.exists() or not txt.exists():
            print(f"Falta el PDF o el texto de {doc_id}; se omite", file=sys.stderr)
            continue
        pdf_key, txt_key = f"corpus/pdf/{pdf.name}", f"corpus/texto/{txt.name}"
        if not args.solo_metadatos:
            s3.upload_file(str(pdf), bucket, pdf_key, ExtraArgs={"ContentType": "application/pdf"})
            s3.upload_file(str(txt), bucket, txt_key, ExtraArgs={"ContentType": "text/plain; charset=utf-8"})

        d = descargas.get(doc_id, {})
        titulo = d.get("titulo", "")
        previo = tabla.get_item(Key={"pk": f"DOC#{doc_id}", "sk": "META"}).get("Item", {})
        item = {**previo, "pk": f"DOC#{doc_id}", "sk": "META", "tipo": "DOC", "id": doc_id,
                "creado": previo.get("creado", ahora), "codigo": titulo.split("|")[-1].strip() or None,
                "fecha": (d.get("fecha") or "").replace("/", "-") or None, "descripcion": d.get("descripcion"),
                "clase": fila["clase"], "confianza": fila["confianza"], "paginas": int(fila["paginas"]),
                "sha256": fila["sha256"], "pdf_key": pdf_key, "txt_key": txt_key,
                # Senales de calidad del manifiesto: las usa el calculo del estrato.
                "senales": json.dumps({k: fila[k] for k in ("ratio_sospechoso", "canonicos_hallados",
                                                            "canonicos_por_pagina", "cobertura_imagen")})}
        tabla.put_item(Item={k: v for k, v in item.items() if v is not None})
        cargados += 1
        print(f"{cargados:3d} {doc_id}", end="\r")
    print(f"\n{cargados} documentos cargados en {bucket}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
