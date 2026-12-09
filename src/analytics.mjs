/* Mesure d'audience Google Analytics 4, reliée au gestionnaire de consentement.
 *
 * Rien ne part sans le choix explicite du visiteur : `window.gtag` n'existe
 * qu'après l'acceptation de la mesure d'audience, et l'état de consentement de
 * tarteaucitron est relu à chaque appel, donc un refus ultérieur coupe tout.
 * Aucun nom, e-mail, identifiant d'élève ou de classe n'est transmis : seulement
 * le type d'action (voir docs/seo-and-analytics.md pour la liste des événements). */

export function analyticsAllowed() {
  return typeof window !== "undefined"
    && typeof window.gtag === "function"
    && window.tarteaucitron?.state?.gtag === true;
}

export function track(name, params = {}) {
  if (!analyticsAllowed()) return;
  try {
    window.gtag("event", name, params);
  } catch { /* la mesure ne doit jamais gêner la classe */ }
}
