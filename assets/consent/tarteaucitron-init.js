/* ============================================================
   Class Odyssey — consentement cookies (tarteaucitron.js)
   Pattern repris de lecagibi.ch, adapté à l'identité Class Odyssey.
   Rien ne se charge avant un choix explicite de l'utilisateur.
   ============================================================ */

// Langue résolue en amont dans index.html (window.tarteaucitronForceLanguage).
var classOdysseyLang = window.tarteaucitronForceLanguage === "en" ? "en" : "fr";

var tarteaucitronCustomText = classOdysseyLang === "en"
  ? {
    alertBigPrivacy:
      "Hi! These cookies keep the app running smoothly and help us improve it " +
      "by showing which pages really help in class. No personal data is shared — " +
      "not yours, not your students'.",
    acceptAll: "Accept all",
    denyAll: "No thanks",
    personalize: "Manage",
    privacyUrl: "Learn more",
    closeBanner: "Hide",
    title: "Cookie settings"
  }
  : {
    alertBigPrivacy:
      "Salut ! Ces cookies gardent l'app fluide et nous aident à l'améliorer, " +
      "en montrant quelles pages servent vraiment en classe. Aucune donnée " +
      "personnelle n'est partagée — ni la vôtre, ni celle de vos élèves.",
    acceptAll: "Tout accepter",
    denyAll: "Non merci",
    personalize: "Gérer",
    privacyUrl: "En savoir plus",
    closeBanner: "Masquer",
    title: "Réglages des cookies"
  };

tarteaucitron.init({
  // Chemin des ressources auto-hébergées : ce fichier vit dans assets/consent/.
  tarteaucitronForceCDN: new URL("tarteaucitron/", document.currentScript.src).href,
  privacyUrl: "https://classodyssey.com/#politique-de-confidentialite",
  bodyPosition: "bottom",
  hashtag: "#tarteaucitron",
  cookieName: "tarteaucitron",
  orientation: "bottom",
  groupServices: false,
  showDetailsOnClick: true,
  // Opt-in strict : les services restent en attente tant que l'utilisateur n'a pas choisi.
  serviceDefaultState: "wait",
  showAlertSmall: false,
  cookieslist: false,
  closePopup: false,
  showIcon: false,
  iconPosition: "BottomRight",
  adblocker: false,
  DenyAllCta: true,
  AcceptAllCta: true,
  highPrivacy: true,
  handleBrowserDNTRequest: false,
  removeCredit: false,
  moreInfoLink: true,
  useExternalCss: false,
  useExternalJs: false,
  readmoreLink: "https://classodyssey.com/#politique-de-confidentialite",
  // Refus aussi simple que l'acceptation : pas de bouton « J'accepte » imposé.
  mandatory: false,
  mandatoryCta: false,
  // Google Consent Mode v2 : les signaux suivent le choix de l'utilisateur.
  // softConsentMode évite tout préchargement de gtag avant consentement :
  // rien ne part vers Google tant que l'utilisateur n'a pas cliqué.
  googleConsentMode: true,
  softConsentMode: true
});

/* ------------------------------------------------------------
   Google Analytics 4
   Identifiant de la propriété « Class Odyssey »
   (Administration → Flux de données → ID de mesure).
   Opt-in strict : aucun script Google n'est chargé tant que
   l'utilisateur n'a pas accepté la mesure d'audience.

   Seul le site public est mesuré : ni le développement local, ni les
   relais personnels, ni un navigateur qui s'est exclu. Pour exclure le
   sien (propriétaire, tests) : ouvrir https://classodyssey.com/?notrack=1
   une fois par navigateur ; ?notrack=0 annule l'exclusion.
   ------------------------------------------------------------ */
(function () {
  var MEASUREMENT_ID = "G-V25NWDELYQ";
  var PUBLIC_HOSTS = ["classodyssey.com", "www.classodyssey.com"];
  var OPT_OUT_KEY = "classodyssey:notrack";
  var optedOut = false;
  try {
    var flag = new URLSearchParams(location.search).get("notrack");
    if (flag === "1") localStorage.setItem(OPT_OUT_KEY, "1");
    else if (flag === "0") localStorage.removeItem(OPT_OUT_KEY);
    optedOut = localStorage.getItem(OPT_OUT_KEY) === "1";
  } catch (error) { /* stockage indisponible : le visiteur reste mesuré s'il accepte */ }

  var measured = PUBLIC_HOSTS.indexOf(location.hostname) !== -1 && !optedOut;
  // Interrupteur officiel de Google : aucun envoi, même si le script se charge.
  window["ga-disable-" + MEASUREMENT_ID] = !measured;
  if (!measured) return;

  tarteaucitron.user.gtagUa = MEASUREMENT_ID;
  tarteaucitron.user.gtagMore = function () {};
  (tarteaucitron.job = tarteaucitron.job || []).push("gtag");
})();

/* ------------------------------------------------------------
   Google Ads — préparé pour plus tard.
   Décommenter et renseigner l'ID de conversion (AW-XXXXXXXXX)
   le jour où des campagnes seront lancées.
   ------------------------------------------------------------ */
// tarteaucitron.user.googleadsId = "AW-XXXXXXXXX";
// tarteaucitron.user.googleadsMore = function () {};
// (tarteaucitron.job = tarteaucitron.job || []).push("googleads");
