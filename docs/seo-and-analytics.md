# Référencement et mesure d'audience

[Documentation](README.md) · sources : [`server/static.mjs`](../server/static.mjs),
[`assets/consent/tarteaucitron-init.js`](../assets/consent/tarteaucitron-init.js),
[`src/analytics.mjs`](../src/analytics.mjs), [`tests/seo.test.mjs`](../tests/seo.test.mjs)

Ce guide dit comment les pages publiques sont trouvées par les moteurs de
recherche et comment l'usage est mesuré. Aucune garantie de classement : le
référencement naturel d'un site neuf prend des semaines à des mois.

## Pages publiques

| Page | Rôle |
| --- | --- |
| `/` | Accueil : connexion enseignant, présentation et questions fréquentes (FR et EN) |
| `/gamification.html`, `/gamification-en.html` | Dossier « La gamification en classe » (paire FR/EN) |
| `/gamifier-sa-classe.html` | Guide : méthode en 6 étapes |
| `/gamification-cours-anglais.html` | Guide : cours d'anglais 7P-8P |
| `/ludification-jeux-en-classe.html` | Guide : ludification, gamification, jeux en classe |

Tout le reste (ateliers 3D, prototypes, hôtes relais) répond
`X-Robots-Tag: noindex`. Seul `https://classodyssey.com` est indexable ;
`www` redirige en 301.

## Ajouter une page publique

1. Créer `ma-page.html` à la racine, sur le modèle d'un guide existant
   (titre de 25 à 70 caractères, description de 100 à 160, un seul `h1`,
   canonical, Open Graph, JSON-LD `Article` + `BreadcrumbList`).
2. L'ajouter à `CANONICAL_PAGES` dans `server/static.mjs` (elle devient aussi
   un point d'entrée servi), puis à `sitemap.xml` avec un `lastmod` réel.
3. Si elle a une traduction : `hreflang` réciproque dans les deux pages **et**
   dans le sitemap.
4. Lier la page depuis l'accueil, le pied de page des guides et au moins un
   guide (aucune page orpheline), ajouter son URL à `llms.txt`.
5. Ajouter son nom à `servedPages()` dans `tests/security-headers.test.mjs`.
6. `npm test` : `tests/seo.test.mjs` contrôle le reste (sitemap, canonical,
   paires de langues, liens et ancres, données structurées, FAQ visibles).

Les pages qui embarquent le gestionnaire de consentement reçoivent
automatiquement les origines Google dans leur `Content-Security-Policy`
(`server/static.mjs`) ; les autres n'en reçoivent aucune.

## Langue de l'accueil : français par défaut

Décision du 2026-12-09 : l'accueil s'ouvre **toujours en français**, quelle que
soit la langue du navigateur (`initLanguage` dans `src/i18n.mjs`). Seul un
choix gardé dans le stockage local (le bouton de langue, ou la langue
enregistrée d'un compte) ouvre l'anglais. Googlebot n'envoie pas d'en-tête de
langue et se présente comme `en-US` : avant, il recevait l'accueil en anglais,
titre et description compris (les deux sont réécrits à l'exécution dans la
langue affichée) ; il indexe maintenant le français, la langue des requêtes
visées. Google déconseille de varier le contenu d'une même adresse selon la
langue de l'internaute : une seule langue par défaut le respecte.

L'anglais reste à un geste, bien en vue : sur l'écran d'accueil, un bouton
« English » (drapeau britannique, texte en toutes lettres, bordure verte) est en
haut à droite, aussi sur téléphone ; en anglais, il devient « Français ». La
bannière cookies suit la même règle (`index.html` répète le choix de
`initLanguage`, et `tests/security-headers.test.mjs` vérifie que les deux
s'accordent). Le texte statique sous l'écran d'accueil est bilingue et suit la
langue affichée. Les guides ont une langue fixe et ne sont pas concernés.

## Mesure d'audience (Google Analytics 4)

- **Propriété** « Class Odyssey » ; identifiant de mesure dans
  `assets/consent/tarteaucitron-init.js`.
- **Consentement strict** (tarteaucitron, Consent Mode v2 « de base ») : tout
  est refusé par défaut, aucun script Google n'est chargé avant « Tout
  accepter », la publicité reste refusée (`ad_storage`, `ad_user_data`,
  `ad_personalization`). Le bandeau est sur toutes les pages publiques :
  les visiteurs arrivent surtout par les guides.
- **Hôtes mesurés** : `classodyssey.com` et `www.classodyssey.com`. Pas de
  mesure en local, sur les relais ni sur un navigateur exclu.
- **S'exclure soi-même** : ouvrir `https://classodyssey.com/?notrack=1` une fois
  par navigateur ; `?notrack=0` annule. L'exclusion repose sur le stockage
  local et sur l'interrupteur officiel `window['ga-disable-<ID>']`.
- **Événements** (aucun nom, e-mail, identifiant, montant ni texte saisi n'est
  transmis ; `track()` ne fait rien sans consentement) :

| Événement | Quand | Paramètres |
| --- | --- | --- |
| `sign_up` | compte créé (e-mail ou Google) | `method` |
| `login` | connexion réussie | `method` |
| `tutorial_begin`, `tutorial_complete` | visite d'accueil commencée, terminée | — |
| `class_created` | classe créée | — |
| `pupil_added` | élève ajouté | — |
| `reward_given` | XP ou pièces attribuées | `reward_type` (`xp`, `coins`), `scope` (`one`, `group`, `class`) |
| `shop_purchase` | achat dans la boutique | `item_type` |

Pour ajouter un événement : `import { track } from "./analytics.mjs"` puis
`track("nom_en_snake_case", { parametre: "valeur" })`, après l'action réussie,
et compléter ce tableau. Vérifier dans GA4 → Admin → DebugView.

La politique de confidentialité (`src/views/legal.mjs`) décrit la mesure
d'audience (pages, parcours, interactions, 14 mois). Si ces événements doivent
y être nommés, modifier le texte et la version des conditions d'utilisation.

## Réglages Google (hors du code)

À faire et à vérifier dans les consoles, avec le compte propriétaire :

- **GA4** : flux Web `https://classodyssey.com` avec l'identifiant ci-dessus ;
  fuseau Europe/Zurich, devise CHF ; conservation des données 14 mois ;
  signaux Google désactivés ; mesures améliorées activées ; événements clés :
  `sign_up`, `class_created`, `reward_given` ; liaison avec la Search Console
  puis publication de la collection « Search Console » dans les rapports.
- **Search Console** : propriété `https://classodyssey.com/` vérifiée (balise
  dans `index.html`) ; sitemap `https://classodyssey.com/sitemap.xml` envoyé ;
  inspection d'URL + demande d'indexation des pages publiques après chaque mise
  en ligne ; suivi hebdomadaire de l'indexation, des requêtes et des pages.
- **Bing Webmaster Tools** (alimente aussi DuckDuckGo, Ecosia et ChatGPT Search) :
  importer le site depuis la Search Console, envoyer le sitemap.

## Vérifications

- `npm test` : contrats SEO, en-têtes, sitemap, consentement et CSP.
- Après mise en ligne : `curl -I https://classodyssey.com/` (canonical, pas de
  `X-Robots-Tag`), test des résultats enrichis de Google sur les guides, et
  URL inspectée dans la Search Console.
