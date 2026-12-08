// Sube el PDF elegido directo a S3 con un POST prefirmado y luego envia el formulario.
const form = document.getElementById("f-extraer");
const archivo = document.getElementById("pdf");
const estado = document.getElementById("estado-subida");
const boton = document.getElementById("btn-extraer");

form.addEventListener("submit", async (ev) => {
  boton.setAttribute("aria-busy", "true");
  boton.disabled = true;
  if (!archivo.files.length) {
    if (!document.getElementById("sel-doc").value) {
      ev.preventDefault(); estado.textContent = "Elige un documento o sube un PDF.";
      boton.removeAttribute("aria-busy"); boton.disabled = false;
    } else { estado.textContent = "Extrayendo… puede tardar hasta un minuto."; }
    return;
  }
  ev.preventDefault();
  estado.textContent = "Subiendo PDF…";
  const r = await fetch("/extraer/subida", { method: "POST" });
  const destino = await r.json();
  const datos = new FormData();
  Object.entries(destino.fields).forEach(([k, v]) => datos.append(k, v));
  datos.append("file", archivo.files[0]);
  const s3 = await fetch(destino.url, { method: "POST", body: datos });
  if (!s3.ok) { estado.textContent = "No se pudo subir el PDF."; boton.disabled = false; return; }
  document.getElementById("clave").value = destino.clave;
  document.getElementById("nombre").value = archivo.files[0].name;
  document.getElementById("sel-doc").value = "";
  estado.textContent = "Extrayendo… puede tardar hasta un minuto.";
  form.submit();
});
