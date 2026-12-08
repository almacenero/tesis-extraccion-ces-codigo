// Al pasar por una fila del registro, resalta en el texto las apariciones de ese campo.
document.querySelectorAll("tr[data-campo]").forEach((fila) => {
  const campo = fila.dataset.campo;
  fila.addEventListener("mouseenter", () => {
    const marcas = document.querySelectorAll(`mark[data-campo="${campo}"]`);
    marcas.forEach((m) => m.classList.add("activa"));
    if (marcas.length) marcas[0].scrollIntoView({ block: "center", behavior: "smooth" });
  });
  fila.addEventListener("mouseleave", () =>
    document.querySelectorAll("mark.activa").forEach((m) => m.classList.remove("activa")));
});
