/* Interactions de la page « La gamification en classe ».
   Progressive enhancement : la page reste complète sans ce script. */

const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/* ---------- Retour en haut ---------- */
const toTop = document.getElementById("to-top");

if (toTop) {
  let ticking = false;
  const onScroll = () => {
    if (ticking) return;
    ticking = true;
    requestAnimationFrame(() => {
      toTop.classList.toggle("is-visible", window.scrollY > 700);
      ticking = false;
    });
  };
  window.addEventListener("scroll", onScroll, { passive: true });
  onScroll();
  toTop.addEventListener("click", () => {
    window.scrollTo({ top: 0, behavior: reduceMotion ? "auto" : "smooth" });
  });
}

/* ---------- Diagramme : une seule animation, à l’entrée dans le champ ---------- */
const chart = document.querySelector(".chart");
if (chart) {
  if (reduceMotion || !("IntersectionObserver" in window)) {
    chart.classList.add("is-drawn");
  } else {
    const chartObserver = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) {
        chart.classList.add("is-drawn");
        chartObserver.disconnect();
      }
    }, { threshold: 0.35 });
    chartObserver.observe(chart);
  }
}

/* ---------- Bascule de langue : mémorise le choix pour l'app ---------- */
document.querySelectorAll("[data-lang-switch]").forEach((link) => {
  link.addEventListener("click", () => {
    try { localStorage.setItem("classquest.lang", link.dataset.langSwitch); } catch { /* stockage indisponible */ }
  });
});
