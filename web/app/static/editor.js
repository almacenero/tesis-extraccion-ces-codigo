// Editor del registro curricular, comun a la anotacion y a la adjudicacion.
//
// El registro es el mismo JSON que producen los enfoques (comun/esquema.py).
// Claves de campo: "codigo_resolucion", "fecha", "<i>.<campo>" y
// "<i>.tabla_resumen.<campo>". Cada campo tiene tres estados: pendiente (no
// revisado), ∅ confirmado (no consta) o con valor. No se envia con pendientes.
// En la adjudicacion, `alternativas` trae, por clave en desacuerdo, [A, B]: esos
// campos empiezan vacios y pendientes hasta elegir A, B u otro valor.

const leer = (id) => JSON.parse(document.getElementById(id).textContent);
const reg = leer("datos-registro");
const alternativas = leer("datos-alternativas");
const conf = leer("datos-config");
const revisados = new Set(conf.revisados || []);
const decisiones = {};
// Adjudicacion: carreras que anoto una sola persona y que el adjudicador decide que no
// corresponden. Se guardan por posicion y no se envian en el registro.
const descartadas = new Set(conf.descartadas || []);
const deDescartada = (clave) => descartadas.has(+clave.split(".")[0]);
const adjudicando = conf.modo === "adjudicar";
const soloLectura = conf.modo === "anotar" && conf.estado === "enviada";
// Verificacion asistida: el registro llega preanotado. `marcas` son los campos dudosos; en
// una resolucion de control se revisan todos. Los campos marcados quedan pendientes hasta
// que la persona los confirma (✓), los corrige o los deja en ∅.
const verif = conf.modo === "anotar" ? conf.verificacion || null : null;
const marcas = new Set(verif ? verif.marcas : []);
function marcado(clave, valor) {
  if (verif.control || marcas.has(clave)) return true;
  const i = +clave.split(".")[0];                  // carreras agregadas por la persona: como al anotar
  return (valor === null || valor === undefined) && i >= verif.carreras;
}
const editor = document.getElementById("editor");
const NOMBRES = {
  codigo_resolucion: "Código de la resolución", fecha: "Fecha de aprobación", articulo: "Artículo",
  tipo_tramite: "Tipo de trámite", institucion: "Institución", carrera: "Carrera", titulo: "Título",
  nivel: "Nivel", tipo_formacion: "Tipo de formación", campo_amplio: "Campo amplio",
  campo_especifico: "Campo específico", campo_detallado: "Campo detallado", modalidad: "Modalidad",
  lugar: "Lugar (sede)", codigo_carrera: "Código de carrera", itinerarios: "Itinerarios",
};
const TRAMITES = { creacion: "Creación", rediseno: "Rediseño", ajuste_sustantivo: "Ajuste sustantivo", otro: "Otro" };
let seleccion = "", sucio = false, enfocado = null;
let calidad = conf.calidad || null;
const CALIDADES = { digital: "Digital (PDF con texto)", optico_legible: "Óptico legible", optico_degradado: "Óptico degradado" };

// En la adjudicacion los desacuerdos empiezan vacios: no se parte de la version de A.
if (adjudicando) {
  Object.keys(alternativas).forEach((k) => { if (!k.endsWith("._solo")) { fijar(k, null); revisados.delete(k); } });
}

const panelTexto = document.getElementById("texto");
const verSeleccion = document.createElement("p");
verSeleccion.className = "seleccion-actual";
panelTexto.parentElement.insertBefore(verSeleccion, panelTexto);
panelTexto.addEventListener("mouseup", () => {
  seleccion = window.getSelection().toString().replace(/\s+/g, " ").trim();
  verSeleccion.textContent = seleccion ? `Selección: «${seleccion.slice(0, 90)}${seleccion.length > 90 ? "…" : ""}» (Alt+C para copiarla al campo activo)` : "";
});

function obtener(clave) {
  const partes = clave.split(".");
  if (partes.length === 1) return reg[clave];
  const c = reg.carreras[+partes[0]];
  return partes.length === 2 ? c[partes[1]] : (c.tabla_resumen || {})[partes[2]];
}

function fijar(clave, valor) {
  const partes = clave.split(".");
  if (partes.length === 1) { reg[clave] = valor; return; }
  const c = reg.carreras[+partes[0]];
  if (!c) return;
  if (partes.length === 2) c[partes[1]] = valor;
  else { c.tabla_resumen = c.tabla_resumen || {}; c.tabla_resumen[partes[2]] = valor; }
}

const vacia = () => Object.fromEntries(
  ["articulo", ...conf.campos, "itinerarios", "tabla_resumen"].map((k) => [k, null]));

function texto(v) { return Array.isArray(v) ? v.join("\n") : v ?? ""; }

function marcar(clave, fila) {
  revisados.add(clave);
  sucio = true;
  fila.classList.remove("pendiente");
  actualizarContador();
}

function campo(clave, nombre, tipo = "texto") {
  const fila = document.createElement("div");
  fila.className = "campo";
  const valor = obtener(clave);
  if (valor === null || valor === undefined) fila.classList.add("es-nulo");
  // Anotando: todo campo vacio sin revisar queda pendiente. Adjudicando: solo los desacuerdos.
  const porRevisar = adjudicando ? (clave in alternativas) : verif ? marcado(clave, valor) : (valor === null || valor === undefined);
  if (!revisados.has(clave) && porRevisar && !soloLectura) fila.classList.add("pendiente");
  if (verif && porRevisar) {
    fila.classList.add("marcado");
    if (verif.notas && verif.notas[clave]) fila.title = verif.notas[clave];
  }
  // El motivo de la marca y los avisos se ven bajo el campo, sin pasar el cursor.
  const explicacion = verif && !soloLectura ? (verif.notas || {})[clave] || (verif.avisos || {})[clave] : null;
  fila.dataset.clave = clave;

  const id = "c-" + clave.replace(/\./g, "-");
  const lab = document.createElement("label");
  lab.htmlFor = id;
  lab.textContent = (NOMBRES[nombre] || nombre) + (conf.criticos.includes(nombre) ? " *" : "");
  let entrada;
  if (tipo === "tramite") {
    entrada = document.createElement("select");
    entrada.add(new Option("—", ""));
    conf.tramites.forEach((t) => entrada.add(new Option(TRAMITES[t] || t, t)));
  } else if (tipo === "lista") {
    entrada = document.createElement("textarea");
    entrada.rows = 2; entrada.placeholder = "uno por línea";
  } else {
    entrada = document.createElement("input");
  }
  entrada.id = id;
  entrada.value = texto(valor);
  entrada.disabled = soloLectura;
  entrada.addEventListener("focus", () => { enfocado = { entrada, fila, clave }; });
  entrada.addEventListener("input", () => {
    const v = entrada.value.trim();
    fijar(clave, v === "" ? null : tipo === "lista" ? v.split("\n").map((s) => s.trim()).filter(Boolean) : v);
    fila.classList.toggle("es-nulo", v === "");
    if (clave in alternativas && !decisiones[clave]) decisiones[clave] = "otro";
    marcar(clave, fila);
  });

  const copiar = boton("⇐", "Copiar el texto seleccionado (Alt+C)", () => copiarSeleccion(entrada));
  copiar.setAttribute("aria-label", `Copiar la selección en ${NOMBRES[nombre] || nombre}`);
  const nulo = boton("∅", "No consta en el documento (Alt+0)", () => marcarNulo(entrada, fila, clave));
  nulo.setAttribute("aria-label", `${NOMBRES[nombre] || nombre}: no consta`);
  fila.append(lab, entrada, copiar, nulo);
  if (verif && !soloLectura) {
    fila.classList.add("con-ok");
    const ok = boton("✓", "Confirmar: comprobado en el PDF y en el texto", () => marcar(clave, fila));
    ok.setAttribute("aria-label", `${NOMBRES[nombre] || nombre}: confirmar el valor`);
    fila.append(ok);
  }

  if (explicacion) {
    const m = document.createElement("small");
    const fuerte = (verif.notas || {})[clave];
    m.className = fuerte ? "motivo" : "motivo aviso-gris";
    m.textContent = (fuerte ? "⚠ " : "ℹ ") + explicacion;
    fila.append(m);
  }
  if (clave in alternativas) {
    fila.classList.add("desacuerdo");
    const alt = document.createElement("div");
    alt.className = "alternativas";
    alternativas[clave].forEach((v, i) => {
      const quien = i === 0 ? "A" : "B";
      alt.append(boton(`${quien}: ${texto(v) || "∅"}`, `Usar el valor de ${quien}`, () => {
        entrada.value = texto(v); entrada.dispatchEvent(new Event("input")); decisiones[clave] = quien;
        fila.classList.toggle("es-nulo", !texto(v));
      }));
    });
    fila.append(alt);
  }
  return fila;
}

function copiarSeleccion(entrada) {
  if (!seleccion) return aviso("Selecciona primero un fragmento del texto de la izquierda.");
  entrada.value = entrada.tagName === "TEXTAREA" ? (entrada.value ? entrada.value + "\n" : "") + seleccion : seleccion;
  entrada.dispatchEvent(new Event("input"));
  seleccion = ""; verSeleccion.textContent = "";        // evita pegar el mismo fragmento dos veces
  window.getSelection().removeAllRanges();
}

function marcarNulo(entrada, fila, clave) {
  entrada.value = ""; fijar(clave, null);
  fila.classList.add("es-nulo");
  if (clave in alternativas && !decisiones[clave]) decisiones[clave] = "otro";
  marcar(clave, fila);
}

function boton(etiqueta, titulo, accion, clase = "outline secondary") {
  const b = document.createElement("button");
  b.type = "button"; b.textContent = etiqueta; b.title = titulo; b.className = clase;
  b.disabled = soloLectura && etiqueta.length <= 2;
  b.addEventListener("click", accion);
  return b;
}

function aviso(texto, tipo = "aviso") {
  const zona = document.getElementById("mensajes");
  zona.className = tipo; zona.textContent = texto;
}

function pendientes() { return [...editor.querySelectorAll(".campo.pendiente")]; }

function actualizarContador() {
  const n = pendientes().length;
  const total = Object.keys(alternativas).filter((k) => !k.endsWith("._solo") && !deDescartada(k)).length;
  const resueltos = Object.keys(decisiones).filter((k) => !deDescartada(k)).length;
  document.getElementById("contador").textContent = soloLectura ? "" :
    (adjudicando ? `Desacuerdos resueltos ${resueltos}/${total} · ` : "") + (n ? `${n} campos por revisar` : "Todos los campos revisados");
}

// Calidad del texto (guía, D5): define el estrato del documento en el análisis.
function campoCalidad() {
  const caja = document.createElement("fieldset");
  caja.className = "campo calidad" + (calidad || soloLectura ? "" : " pendiente");
  const leyenda = document.createElement("legend");
  leyenda.textContent = "Calidad del texto *";
  caja.append(leyenda);
  Object.entries(CALIDADES).forEach(([valor, nombre], i) => {
    const etiqueta = document.createElement("label");
    const radio = document.createElement("input");
    radio.type = "radio"; radio.name = "calidad"; radio.value = valor;
    radio.checked = calidad === valor; radio.disabled = soloLectura;
    radio.addEventListener("change", () => { calidad = valor; sucio = true; caja.classList.remove("pendiente"); actualizarContador(); });
    const quien = (conf.calidades || []).map((c, j) => (c === valor ? (j ? "B" : "A") : "")).filter(Boolean).join(" y ");
    etiqueta.append(radio, " " + nombre + (quien ? ` (${quien})` : ""));
    caja.append(etiqueta);
  });
  if ((conf.calidades || []).length) caja.classList.add("desacuerdo");
  return caja;
}

function dibujar() {
  editor.replaceChildren();
  editor.append(campoCalidad(), campo("codigo_resolucion", "codigo_resolucion"), campo("fecha", "fecha"));
  reg.carreras.forEach((c, i) => {
    const caja = document.createElement("div");
    caja.className = "carrera";
    const titulo = document.createElement("h6");
    titulo.textContent = `Carrera ${i + 1}`;
    const solo = alternativas[`${i}._solo`];
    if (solo) {
      const marca = document.createElement("small");
      marca.className = "solo-uno"; marca.textContent = ` — anotada solo por ${solo}: decidir si corresponde`;
      titulo.append(marca);
      if (adjudicando) titulo.append(boton(descartadas.has(i) ? "Restaurar" : "Descartar: no corresponde",
        "Una carrera descartada no entra en el patrón de referencia", () => {
          if (descartadas.has(i)) descartadas.delete(i); else descartadas.add(i);
          sucio = true; dibujar();
        }));
    }
    if (descartadas.has(i)) {
      caja.classList.add("descartada"); caja.style.opacity = "0.55";
      const nota = document.createElement("small");
      nota.textContent = "Descartada: no se guardará en el patrón de referencia.";
      caja.append(titulo, nota); editor.append(caja);
      return;
    }
    // En la adjudicacion no se eliminan carreras: los desacuerdos se identifican por posicion.
    if (!soloLectura && !adjudicando) titulo.append(boton("Eliminar", "Quitar esta carrera", () => {
      if (confirm("¿Quitar esta carrera?")) { reg.carreras.splice(i, 1); sucio = true; dibujar(); }
    }));
    // Resolucion de control: tras comparar la fila entera con el PDF, se confirma de una vez.
    if (verif && verif.control && !soloLectura && i < verif.carreras) titulo.append(boton(
      "✓ Fila revisada con el PDF", "Confirma todos los campos de esta carrera: úsalo solo después de comparar la fila con el PDF",
      () => {
        caja.querySelectorAll(".campo[data-clave]").forEach((f) => marcar(f.dataset.clave, f));
      }, "outline"));
    caja.append(titulo, campo(`${i}.articulo`, "articulo"));
    conf.campos.forEach((k) => caja.append(campo(`${i}.${k}`, k, k === "tipo_tramite" ? "tramite" : "texto")));
    caja.append(campo(`${i}.itinerarios`, "itinerarios", "lista"));

    const tiene = document.createElement("label");
    const marca = document.createElement("input");
    marca.type = "checkbox"; marca.checked = !!c.tabla_resumen; marca.disabled = soloLectura;
    marca.addEventListener("change", () => {
      c.tabla_resumen = marca.checked ? Object.fromEntries(conf.tabla.map((k) => [k, null])) : null; sucio = true; dibujar();
    });
    tiene.append(marca, " La resolución tiene tabla resumen para esta carrera");
    caja.append(tiene);
    if (c.tabla_resumen) conf.tabla.forEach((k) => caja.append(campo(`${i}.tabla_resumen.${k}`, k)));
    editor.append(caja);
  });

  const acciones = document.createElement("div");
  acciones.className = "acciones";
  const contador = document.createElement("small"); contador.id = "contador";
  const mensajes = document.createElement("small"); mensajes.id = "mensajes";
  if (!soloLectura) {
    if (!adjudicando) acciones.append(boton("+ Carrera", "Agregar una carrera aprobada", () => {
      reg.carreras.push(vacia()); sucio = true; dibujar();
    }, "secondary"));
    if (conf.modo === "anotar") {
      acciones.append(boton("Guardar borrador", "Guardar sin cerrar", () => enviar("borrador"), "outline"),
                      boton("Enviar anotación", "Cerrar la anotación: no podrá modificarse", () => enviar("enviada"), ""));
    } else {
      acciones.append(boton("Guardar adjudicación", "Guardar el patrón de referencia", () => enviar("adjudicada"), ""));
    }
  }
  acciones.append(contador, mensajes);
  editor.append(acciones);
  actualizarContador();
}

function validar(estado) {
  if (estado === "borrador") return true;
  const faltan = pendientes();
  if (faltan.length) {
    faltan[0].scrollIntoView({ block: "center" });
    aviso(`Faltan ${faltan.length} campos por revisar (resaltados en amarillo): escribe un valor o pulsa ∅ si no consta.`);
    return false;
  }
  if (reg.fecha && !/^\d{4}-\d{2}-\d{2}$/.test(reg.fecha)) { aviso("La fecha debe tener el formato AAAA-MM-DD."); return false; }
  const sinTramite = reg.carreras.findIndex((c, i) => !c.tipo_tramite && !descartadas.has(i));
  if (sinTramite >= 0) { aviso(`Falta el tipo de trámite de la carrera ${sinTramite + 1}.`); return false; }
  if (!reg.carreras.length && !confirm("La resolución queda sin carreras (por ejemplo, una no aprobación). ¿Es correcto?")) return false;
  if (estado === "enviada" && !confirm("Al enviar, la anotación queda cerrada. ¿Continuar?")) return false;
  return true;
}

// Copia local del trabajo sin guardar: sobrevive a una sesion caducada, a un fallo de
// red o a cerrar la pestana. Se borra cuando el servidor confirma el guardado.
const CLAVE_COPIA = `copia:${conf.destino}`;
function guardarCopia() {
  try {
    localStorage.setItem(CLAVE_COPIA, JSON.stringify(
      { registro: reg, revisados: [...revisados], decisiones, calidad, descartadas: [...descartadas], hora: Date.now() }));
  } catch (e) { /* almacenamiento no disponible: se sigue sin copia */ }
}
function borrarCopia() { try { localStorage.removeItem(CLAVE_COPIA); } catch (e) { /* nada */ } }
function recuperarCopia() {
  if (soloLectura) return borrarCopia();
  let copia = null;
  try { copia = JSON.parse(localStorage.getItem(CLAVE_COPIA)); } catch (e) { return; }
  if (!copia || !copia.registro) return;
  if (JSON.stringify(copia.registro) === JSON.stringify(reg) && copia.calidad === calidad && !(copia.descartadas || []).length) return borrarCopia();
  const hora = new Date(copia.hora).toLocaleString("es-EC", { dateStyle: "short", timeStyle: "short" });
  if (!confirm(`Hay cambios de este documento que no llegaron a guardarse en el servidor (${hora}). ¿Recuperarlos?`)) return borrarCopia();
  Object.keys(reg).forEach((k) => delete reg[k]);
  Object.assign(reg, copia.registro);
  revisados.clear(); (copia.revisados || []).forEach((k) => revisados.add(k));
  Object.assign(decisiones, copia.decisiones || {});
  calidad = copia.calidad || null;
  descartadas.clear(); (copia.descartadas || []).forEach((i) => descartadas.add(i));
  sucio = true;
}

function avisoSinGuardar(texto) {
  guardarCopia();
  const zona = document.getElementById("mensajes");
  zona.className = "error"; zona.textContent = texto + " ";
  const enlace = document.createElement("a");
  enlace.href = "/login"; enlace.target = "_blank"; enlace.rel = "noopener";
  enlace.textContent = "Iniciar sesión en otra pestaña";
  zona.append(enlace, " y luego pulsa «Guardar borrador» aquí. No cierres esta pestaña: hay una copia de tu trabajo en este navegador.");
  zona.scrollIntoView({ block: "center" });
}

async function enviar(estado, automatico = false) {
  if (!automatico && !validar(estado)) return;
  // Las carreras descartadas en la adjudicacion no forman parte del patron.
  const registro = descartadas.size ? { ...reg, carreras: reg.carreras.filter((_, i) => !descartadas.has(i)) } : reg;
  let r;
  try {
    r = await fetch(conf.destino, {
      method: "POST", headers: { "Content-Type": "application/json" }, redirect: "manual",
      body: JSON.stringify({ registro, estado, decisiones, revisados: [...revisados], calidad, descartadas: [...descartadas] }),
    });
  } catch (e) {
    return avisoSinGuardar("NO SE GUARDÓ: no hay conexión con el servidor.");
  }
  if (r.status === 401 || r.type === "opaqueredirect" || r.redirected) {
    return avisoSinGuardar("NO SE GUARDÓ: tu sesión caducó.");
  }
  const cuerpo = await r.json().catch(() => ({}));
  if (!r.ok) { guardarCopia(); return aviso(cuerpo.detail || "No se pudo guardar.", "error"); }
  sucio = false;
  borrarCopia();
  document.getElementById("estado").textContent = cuerpo.estado;
  aviso(`Guardado ${new Date().toLocaleTimeString("es-EC", { hour: "2-digit", minute: "2-digit" })}`, "ok");
  if (cuerpo.estado === "enviada") location.reload();
}

// Atajos: Alt+C copia la seleccion al campo activo; Alt+0 marca ∅.
document.addEventListener("keydown", (ev) => {
  if (!ev.altKey || !enfocado || soloLectura) return;
  if (ev.code === "KeyC") { ev.preventDefault(); copiarSeleccion(enfocado.entrada); }
  if (ev.code === "Digit0") { ev.preventDefault(); marcarNulo(enfocado.entrada, enfocado.fila, enfocado.clave); }
});
// Autoguardado del borrador y aviso al salir con cambios sin guardar.
if (conf.modo === "anotar" && !soloLectura) setInterval(() => { if (sucio) enviar("borrador", true); }, 60000);
if (!soloLectura) setInterval(() => { if (sucio) guardarCopia(); }, 3000);
window.addEventListener("beforeunload", (ev) => { if (sucio && !soloLectura) { guardarCopia(); ev.preventDefault(); ev.returnValue = ""; } });

recuperarCopia();
dibujar();
