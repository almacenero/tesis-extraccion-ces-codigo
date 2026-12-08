# Cliente no oficial — Gaceta Oficial del CES

## Conclusión: **no existe API pública**

`https://gaceta.ces.gob.ec/` es una aplicación **JSF / Jakarta Faces 4 + PrimeFaces 15**
con estado de sesión en el servidor. Comprobado:

| Prueba | Resultado |
|---|---|
| `/api`, `/rest`, `/api/v1`, `/ws` | 404 |
| `/swagger.json`, `/openapi.json`, `/v3/api-docs`, `/q/openapi` | 404 |
| `/robots.txt`, `/sitemap.xml` | 404 |
| URL estable por documento | no existe (`?id_documento=N` **no** funciona por sí sola) |

`gaceta_client.py` replica el mismo diálogo HTTP del navegador, así que funciona
como una API de facto. **Verificado descargando PDFs reales.**

## Cómo funciona

```
1. GET  /inicio.html                          -> JSESSIONID + ViewState
2. POST ajax  j_idt52                         -> activa "Gaceta Oficial CES"
3. POST ajax  linkBusquedaSimple / linkBusquedaAVA  -> tabla de resultados (10/pág)
4. POST ajax  tablaResultados_pagination      -> resto de páginas
5. POST form  tablaResultados:N:j_idt132      -> 302 a /inicio.html?id_documento=NNN
6. POST ajax  (auto-disparado tras el 302)    -> ** carga el PDF en la sesión **
7. GET  /documento_oficial.pdf                -> el PDF
```

El paso **6 es el no evidente**: sin él, el paso 7 devuelve
`<b>Documento PDF no encontrado</b>` aunque el redirect del paso 5 sea correcto.
El servlet `/documento_oficial.pdf` no acepta parámetros: sirve el documento
"actual" de la sesión.

## Uso

```bash
python3 -m venv .venv && .venv/bin/pip install requests

# listar sin descargar
.venv/bin/python gaceta_client.py "universidad" --solo-listar -n 20

# descargar 50 estatutos que mencionen "Cuenca"
.venv/bin/python gaceta_client.py "Cuenca" -t estatutos -n 50 -o corpus/
```

Como librería:

```python
from gaceta_client import GacetaCES
from pathlib import Path

g = GacetaCES().abrir()

total = g.buscar("universidad")                              # búsqueda simple
total = g.buscar_avanzada(texto="posgrado", tipo_doc="resoluciones")  # con filtros

for pag in range(0, total // 10 + 1):
    for fila in g.pagina(pag):                # {titulo, fecha, descripcion, ...}
        g.descargar_pdf(fila, Path("corpus") / f"{fila['indice_fila']}.pdf")
```

### Tipos documentales (`-t` / `tipo_doc`)

`actas`, `acuerdos`, `estatutos`, `fe_de_erratas`, `fichas_descriptivas`,
`guias`, `informes`, `instructivo`, `memorando`, `normas`, `razon`,
`reglamentos`, `resoluciones`, `todos`

Otros filtros de `buscar_avanzada`: `tipo_sesion` (`Ordinaria`/`Extraordinaria`),
`institucion`, `num_sesion`.

## Advertencias

- **Frágil por diseño.** Los ids `j_idt52`, `j_idt66`, `j_idt132`, `j_idt104`, `j_idt187`
  los autogenera JSF y **cambian si el CES redespliega la app**. El código localiza
  algunos por regex, pero otros están fijos. Si algo deja de funcionar, vuelve a
  capturar los `POST` con las DevTools del navegador.
- **Una sesión = un documento a la vez.** No paralelices sobre la misma sesión;
  usa varias instancias de `GacetaCES` si necesitas concurrencia (con moderación).
- Hay una pausa de 0.4 s entre peticiones (`GacetaCES(pausa=...)`). Es un servidor
  público de una entidad del Estado: no lo satures.
- El corpus completo son 47.412 documentos (medido el 2026-09-05: 10.743 resoluciones, 938 actas, 65 reglamentos). A este ritmo, descargarlo entero
  toma varias horas y muchos GB (hay PDFs de 26 MB).
- Revisa las condiciones de uso del CES antes de una descarga masiva.
