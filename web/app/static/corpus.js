// Filtro del corpus y, para administradores, seleccion de documentos del patron.
const sinTildes = (s) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
const filas = document.querySelectorAll("#tabla-corpus tbody tr");
document.getElementById("filtro").addEventListener("input", (ev) => {
  const q = sinTildes(ev.target.value);
  filas.forEach((f) => (f.hidden = !sinTildes(f.textContent).includes(q)));
});
document.getElementById("todos")?.addEventListener("change", (ev) =>
  filas.forEach((f) => { if (!f.hidden) f.querySelector(".sel").checked = ev.target.checked; }));
async function marcar(valor) {
  const ids = [...document.querySelectorAll(".sel:checked")].map((c) => c.value);
  if (!ids.length) return alert("No hay documentos seleccionados.");
  await fetch("/corpus/patron", { method: "POST", headers: { "Content-Type": "application/json" },
                                  body: JSON.stringify({ ids, en_patron: valor }) });
  location.reload();
}
document.getElementById("marcar")?.addEventListener("click", () => marcar(true));
document.getElementById("desmarcar")?.addEventListener("click", () => marcar(false));
