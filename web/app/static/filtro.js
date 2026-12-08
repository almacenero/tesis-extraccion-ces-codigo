// Filtro de texto libre sobre las filas de la tabla de la pagina.
const filtro = document.getElementById("filtro");
const filas = document.querySelectorAll("tbody tr");
const contador = document.getElementById("n-filas");
const sinTildes = (s) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
filtro?.addEventListener("input", () => {
  const q = sinTildes(filtro.value);
  let visibles = 0;
  filas.forEach((f) => {
    const ok = sinTildes(f.textContent).includes(q);
    f.hidden = !ok; visibles += ok;
  });
  if (contador) contador.textContent = visibles;
});
