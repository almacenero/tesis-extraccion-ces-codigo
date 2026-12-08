#!/usr/bin/env python3
"""
Descarga reanudable de documentos de la Gaceta Oficial del CES.

Pensado para el servidor real, que es fragil: da ConnectTimeout con frecuencia y
la sesion se pierde. Por eso:

  - guarda el estado tras CADA documento, asi que se puede interrumpir y
    reanudar sin perder trabajo ni volver a bajar lo mismo;
  - reabre la sesion y reintenta con espera creciente ante cualquier fallo;
  - muestrea paginas repartidas por todo el conjunto de resultados en vez de
    tomar las primeras N, que serian todas del mismo ano.

Uso:
    python3 descargar.py "carrera" -t resoluciones -n 100 \
            -o 03_Datos/crudos --estado 03_Datos/manifiesto/descargas.csv

Reanudar: volver a ejecutar el mismo comando. Lo ya bajado se omite.
"""

import argparse
import csv
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "gaceta_ces"))
from gaceta_client import GacetaCES  # noqa: E402

CAMPOS = ["id_documento", "archivo", "bytes", "titulo", "fecha", "descripcion",
          "consulta", "tipo", "pagina", "indice_fila"]


def cargar_estado(ruta: Path) -> dict:
    if not ruta.exists():
        return {}
    with ruta.open(encoding="utf-8") as fh:
        return {f["id_documento"]: f for f in csv.DictReader(fh) if f.get("id_documento")}


def guardar_estado(ruta: Path, filas: dict) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_suffix(ruta.suffix + ".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=CAMPOS)
        w.writeheader()
        # El id puede ser el numerico del servidor o, si no lo devolvio, el
        # nombre del archivo. Ordenar tolerando ambos.
        def clave(f):
            idd = f["id_documento"]
            return (0, int(idd), "") if idd.isdigit() else (1, 0, idd)

        w.writerows(sorted(filas.values(), key=clave))
    tmp.replace(ruta)          # escritura atomica: nunca deja el estado a medias


def abrir_sesion(consulta: str, tipo: str, pausa: float) -> GacetaCES:
    g = GacetaCES(pausa=pausa).abrir()
    g.buscar_avanzada(texto=consulta, tipo_doc=tipo)
    return g


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("consulta", help="texto a buscar")
    ap.add_argument("-t", "--tipo", default="resoluciones")
    ap.add_argument("-n", "--max", type=int, default=100, help="documentos a bajar")
    ap.add_argument("-o", "--salida", default="03_Datos/crudos")
    ap.add_argument("--estado", default="03_Datos/manifiesto/descargas.csv")
    ap.add_argument("--por-pagina", type=int, default=3,
                    help="documentos a tomar de cada pagina muestreada")
    ap.add_argument("--pausa", type=float, default=0.8,
                    help="segundos entre peticiones (es un servidor publico)")
    ap.add_argument("--semilla", type=int, default=42)
    args = ap.parse_args()

    salida = Path(args.salida)
    salida.mkdir(parents=True, exist_ok=True)
    ruta_estado = Path(args.estado)
    estado = cargar_estado(ruta_estado)
    if estado:
        print(f"Reanudando: {len(estado)} documentos ya descargados.\n")

    try:
        g = abrir_sesion(args.consulta, args.tipo, args.pausa)
    except Exception as e:
        print(f"No se pudo abrir la sesion: {type(e).__name__}", file=sys.stderr)
        return 1
    total = g.total
    n_paginas = max(1, total // 10)
    print(f"Consulta {args.consulta!r} tipo={args.tipo} -> {total} documentos "
          f"({n_paginas} paginas)\n")

    # Una sesion por documento. Tras descargar un PDF, la aplicacion JSF deja la
    # vista en la pagina del documento y la paginacion deja de responder: pedir
    # otra pagina devuelve vacio, y pedir otra fila reenvia el PDF anterior. Es
    # mas lento, pero es la unica forma de que el muestreo sea correcto.
    del g

    posiciones = [(p, f) for p in range(n_paginas) for f in range(10)]
    random.seed(args.semilla)
    random.shuffle(posiciones)

    nuevos, revisados = 0, 0
    for pag, idx in posiciones:
        if nuevos >= args.max:
            break
        destino = salida / f"ces_{args.tipo}_{pag:04d}_{idx:02d}.pdf"
        if destino.exists() and destino.stat().st_size > 1000:
            continue
        revisados += 1

        meta = fila = None
        for intento in range(3):
            try:
                g = abrir_sesion(args.consulta, args.tipo, args.pausa)
                filas = g.pagina(pag)
                if idx >= len(filas):
                    break
                fila = filas[idx]
                meta = g.descargar_pdf(fila, destino)
                break
            except Exception as e:
                if intento == 2:
                    print(f"  p{pag:>4} f{idx:>2}: se omite tras 3 intentos "
                          f"({type(e).__name__})", flush=True)
                time.sleep(4 * (intento + 1))
        if not meta or not fila:
            continue

        idd = meta.get("id_documento") or destino.stem
        if idd in estado:
            destino.unlink(missing_ok=True)   # el servidor reenvio uno ya visto
            continue
        estado[idd] = {
            "id_documento": idd, "archivo": destino.name, "bytes": meta["bytes"],
            "titulo": fila["titulo"], "fecha": fila["fecha"],
            "descripcion": fila["descripcion"], "consulta": args.consulta,
            "tipo": args.tipo, "pagina": pag, "indice_fila": idx,
        }
        guardar_estado(ruta_estado, estado)   # tras cada documento
        nuevos += 1
        print(f"  [{nuevos:>4}/{args.max}] p{pag:>4} f{idx:>2} id={idd:>7} "
              f"{meta['bytes'] / 1e6:>6.2f} MB  {fila['fecha']}", flush=True)

    total_bytes = sum(int(f["bytes"]) for f in estado.values())
    print(f"\n{len(estado)} documentos en total · {total_bytes/1e9:.2f} GB")
    print(f"Estado: {ruta_estado}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
