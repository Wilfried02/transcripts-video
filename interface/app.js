"use strict";

// Tout texte venu d'internet passe par textContent : il ne peut jamais devenir du code.
const $ = (id) => document.getElementById(id);
const NOMS = { youtube: "YouTube", x: "X", linkedin: "LinkedIn", fichier: "PC" };
const PAGES = { chaine: "chaîne", playlist: "playlist", page: "page web" };
const ATTENTE_VISIBLE = 10; // au-delà, une chaîne entière noierait le reste
const langues = new Intl.DisplayNames("fr", { type: "language" });
let api, version = -1, etat = { taches: [], bibliotheque: [] }, ouvert = null;

function creer(balise, classe, texte) {
  const element = document.createElement(balise);
  if (classe) element.className = classe;
  if (texte !== undefined) element.textContent = texte;
  return element;
}

function ecrire(element, texte) {
  if (element.textContent !== texte) element.textContent = texte;
}

/** Met une liste à jour sans recréer ses lignes : un clic en cours n'est jamais perdu. */
function synchroniser(liste, donnees, cle, fabriquer, majLigne) {
  const anciennes = new Map([...liste.children].map((li) => [li.dataset.cle, li]));
  donnees.forEach((donnee, rang) => {
    const id = donnee[cle];
    let li = anciennes.get(id);
    anciennes.delete(id);
    if (!li) {
      li = fabriquer(donnee);
      li.dataset.cle = id;
    }
    majLigne(li, donnee);
    if (liste.children[rang] !== li) liste.insertBefore(li, liste.children[rang] || null);
  });
  anciennes.forEach((li) => li.remove());
}

// --- Saisie ---------------------------------------------------------------

const pluriel = (n, mot) => `${n} ${mot}${n > 1 ? "s" : ""}`;

function montrerRefus(refus) {
  $("refus").replaceChildren(...refus.map(([texte, raison]) =>
    creer("li", "", `${texte.length > 60 ? texte.slice(0, 60) + "…" : texte} : ${raison}.`)));
}

let analyse = 0;
async function analyser() {
  const demande = ++analyse;
  const { compte, videos, pages, refus } = await api.analyser($("liens").value);
  if (demande !== analyse) return; // une frappe plus récente a pris le relais
  const detail = Object.entries(compte).map(([genre, n]) =>
    PAGES[genre] ? pluriel(n, PAGES[genre]) : `${n} ${NOMS[genre]}`).join(", ");
  ecrire($("bilan"), detail ? `Reconnu : ${detail}` : "");
  ecrire($("recuperer"), pages && !videos ? "Voir les vidéos"
    : videos > 1 ? `Récupérer ${pluriel(videos, "vidéo")}` : "Récupérer");
  $("recuperer").disabled = !(videos + pages);
  montrerRefus(refus);
}

async function lancer(evenement) {
  evenement.preventDefault();
  if ($("recuperer").disabled) return;
  const { refus, pages } = await api.ajouter($("liens").value);
  // Les vidéos passent dans la liste. Restent dans la zone les liens à corriger, et les
  // pages, jusqu'à ce que leurs vidéos soient choisies.
  $("liens").value = [...pages, ...refus.map(([texte]) => texte)].join("\n");
  await analyser();
  onglet("file");
  await rafraichir();
  if (pages.length) await explorer(pages);
}

// --- Choix des vidéos d'une chaîne ou d'une page ---------------------------------

let explorees = [], recherche = 0;

/** La partie droite montre une seule chose à la fois. */
function afficher(partie) {
  for (const id of ["accueil", "transcript", "choix", "file"]) $(id).hidden = id !== partie;
  $("lecture").scrollTop = 0;
}

function montrerRecherche(nombre) {
  ecrire($("c-infos"), nombre ? `${pluriel(nombre, "vidéo")} pour l'instant.` : "Lecture de la page.");
}

function dureeLisible(secondes) {
  if (!secondes) return "";
  const deux = (n) => String(n).padStart(2, "0");
  const h = Math.floor(secondes / 3600), m = Math.floor(secondes / 60) % 60, s = Math.floor(secondes % 60);
  return h ? `${h}:${deux(m)}:${deux(s)}` : `${m}:${deux(s)}`;
}

async function explorer(pages) {
  const demande = ++recherche;
  explorees = pages;
  ouvert = null;
  montrerEnregistres();
  $("c-titre").textContent = "Recherche des vidéos";
  montrerRecherche(0);
  $("c-erreurs").replaceChildren();
  $("c-groupes").replaceChildren();
  $("c-valider").hidden = $("c-outils").hidden = true;
  $("c-annuler").textContent = "Annuler";
  $("c-filtre").value = "";
  afficher("choix");
  const reponse = await api.explorer(pages);
  if (!reponse || demande !== recherche) return;
  montrerChoix(reponse);
}

function montrerChoix(pages) {
  const bonnes = pages.filter((p) => !p.erreur);
  $("c-titre").textContent = bonnes.map((p) => p.titre).join(", ") || "Aucune vidéo trouvée";
  $("c-erreurs").replaceChildren(...pages.filter((p) => p.erreur).map((p) => creer("li", "", `${p.titre} : ${p.erreur}`)));
  const groupes = bonnes.flatMap((p) => p.groupes.map((g) =>
    ({ ...g, titre: bonnes.length > 1 ? [p.titre, g.titre].filter(Boolean).join(", ") : g.titre })));
  $("c-groupes").replaceChildren(...groupes.map((groupe) => {
    const section = creer("section"), liste = creer("ul");
    if (groupes.length > 1) section.append(creer("h3", "", `${groupe.titre} (${groupe.videos.length})`));
    liste.append(...groupe.videos.map((video) => {
      const li = creer("li"), etiquette = creer("label"), coche = creer("input");
      coche.type = "checkbox";
      coche.value = video.cle;
      coche.checked = !video.empeche;
      coche.disabled = Boolean(video.empeche);
      etiquette.append(coche, creer("span", "duree", dureeLisible(video.duree)), creer("span", "nom", video.titre));
      if (video.empeche) etiquette.append(creer("span", "empeche", video.empeche));
      li.dataset.texte = sansAccent(video.titre);
      li.append(etiquette);
      return li;
    }));
    section.append(liste);
    return section;
  }));
  $("c-valider").hidden = !bonnes.length;
  $("c-outils").hidden = document.querySelectorAll("#c-groupes li").length < 2;
  $("c-annuler").textContent = bonnes.length ? "Annuler" : "Fermer";
  compterChoix();
}

const coches = (selecteur) => [...document.querySelectorAll(`#c-groupes li:not([hidden]) input${selecteur}`)];

/** Mesuré fin décembre 2026 : une vidéo par minute, puis de 3 à 30 par heure avec les blocages. */
function dureePrevue() {
  const videos = document.querySelectorAll('#c-groupes input:checked[value^="youtube:"]').length;
  if (videos < 6) return "";
  if (videos <= 30) return ` Compte environ ${videos} minutes, fenêtre ouverte, si YouTube ne bloque pas.`;
  return " Compte plusieurs heures, parfois plusieurs jours : YouTube bloque souvent les longues listes, et le programme attend puis reprend tout seul.";
}

function compterChoix() {
  const toutes = document.querySelectorAll("#c-groupes input");
  const choisies = document.querySelectorAll("#c-groupes input:checked").length;
  const bloquees = document.querySelectorAll("#c-groupes input:disabled").length;
  if (toutes.length) {
    ecrire($("c-infos"), `${pluriel(toutes.length, "vidéo")}`
      + (bloquees ? `, dont ${bloquees} déjà enregistrée${bloquees > 1 ? "s" : ""} ou indisponible${bloquees > 1 ? "s" : ""}` : "")
      + (choisies ? `. Décoche celles que tu ne veux pas.${dureePrevue()}` : "."));
  } else ecrire($("c-infos"), "");
  $("c-valider").disabled = !choisies;
  $("c-valider").textContent = choisies ? `Récupérer ${pluriel(choisies, "vidéo")}` : "Récupérer";
  const libres = coches(":enabled");
  $("c-tout").hidden = !libres.length;
  ecrire($("c-tout"), libres.every((c) => c.checked) ? "Tout décocher" : "Tout cocher");
}

function toutCocher() {
  const libres = coches(":enabled"), valeur = !libres.every((c) => c.checked);
  for (const coche of libres) coche.checked = valeur;
  compterChoix();
}

function filtrerChoix() {
  const mots = sansAccent($("c-filtre").value).split(/\s+/);
  for (const li of document.querySelectorAll("#c-groupes li")) li.hidden = !mots.every((m) => li.dataset.texte.includes(m));
  for (const section of $("c-groupes").children) section.hidden = !section.querySelector("li:not([hidden])");
  compterChoix();
}

async function validerChoix() {
  $("c-valider").disabled = true;
  await api.ajouter_trouvees([...document.querySelectorAll("#c-groupes input:checked")].map((c) => c.value));
  await quitterChoix();
  onglet("file");
  await rafraichir();
}

/** Abandonne la recherche ou la liste affichée ; les liens collés restent dans la zone. */
function allerAccueil() {
  recherche++;
  api.annuler_exploration();
  ouvert = null;
  montrerEnregistres();
  afficher("accueil");
}

async function quitterChoix() {
  recherche++;
  api.annuler_exploration();
  afficher("accueil");
  // Ces pages sont réglées ; ce qui a été collé entre-temps reste.
  $("liens").value = $("liens").value.split("\n").filter((l) => !explorees.includes(l.trim())).join("\n");
  await analyser();
}

// --- Gestion de l'attente ------------------------------------------------------

const nomTache = (tache) => tache.titre || tache.lien.replace(/^https:\/\/(www\.)?/, "").split("\\").pop();
const enAttente = () => etat.taches.filter((t) => t.etat === "attente");
const lignesFile = (selecteur) => [...document.querySelectorAll(`#f-liste li:not([hidden]) input${selecteur}`)];

function ouvrirFile() {
  allerAccueil();
  $("f-filtre").value = "";
  $("f-liste").replaceChildren();
  afficher("file");
  montrerFile();
}

function montrerFile() {
  if ($("file").hidden) return;
  const attente = enAttente(), mots = sansAccent($("f-filtre").value).split(/\s+/);
  ecrire($("f-titre"), attente.length ? `${pluriel(attente.length, "vidéo")} en attente` : "Aucune vidéo en attente");
  synchroniser($("f-liste"), attente, "cle", (tache) => {
    const li = creer("li"), etiquette = creer("label"), coche = creer("input");
    coche.type = "checkbox";
    coche.value = tache.cle;
    etiquette.append(coche, creer("span", "duree"), creer("span", "nom"));
    li.append(etiquette);
    return li;
  }, (li, tache) => {
    const [, rang, nom] = li.firstChild.children;
    ecrire(rang, String(attente.indexOf(tache) + 1));
    ecrire(nom, nomTache(tache));
    const texte = sansAccent(nomTache(tache));
    li.hidden = !mots.every((m) => texte.includes(m));
  });
  compterFile();
}

function compterFile() {
  const choisies = lignesFile(":checked").length, visibles = lignesFile("");
  $("f-devant").disabled = $("f-retirer").disabled = !choisies;
  ecrire($("f-retirer"), choisies ? `Retirer ${pluriel(choisies, "vidéo")}` : "Retirer");
  $("f-tout").hidden = !visibles.length;
  ecrire($("f-tout"), choisies === visibles.length ? "Tout décocher" : "Tout cocher");
}

/** N'agit que sur les vidéos cochées et visibles : jamais sur une ligne cachée par la recherche. */
async function agirFile(action) {
  const choisies = lignesFile(":checked");
  const cles = choisies.map((c) => c.value);
  for (const coche of choisies) coche.checked = false;
  await agir(action, cles);
  $("lecture").scrollTop = 0;
}

// --- Tableau de bord --------------------------------------------------------------

const heureLisible = (secondes) =>
  new Date(secondes * 1000).toLocaleTimeString("fr", { hour: "2-digit", minute: "2-digit" });

function montrerBord() {
  const attente = enAttente().length, textes = etat.bibliotheque;
  const actif = attente || textes.length;
  if ($("aide").hidden || $("bord").hidden === Boolean(actif)) $("aide").open = !actif;
  $("aide").hidden = false; // caché au démarrage, le temps de savoir quoi montrer
  $("bord").hidden = !actif;
  if (!actif) return;
  ecrire($("b-titre"), attente ? `${pluriel(attente, "vidéo")} en attente` : `${pluriel(textes.length, "texte")} dans ton dossier`);
  const youtube = enAttente().filter((t) => t.genre === "youtube").length;
  const recents = textes.filter((t) => t.cle.startsWith("youtube:") && Date.now() / 1000 - t.ordre < 3 * 3600).length;
  const phrases = [];
  if (attente) phrases.push(`${pluriel(textes.length, "texte")} déjà dans ton dossier.`);
  if (youtube && etat.pause_youtube) phrases.push(`YouTube a bloqué la connexion, reprise automatique à ${heureLisible(etat.pause_youtube)}.`);
  if (youtube > 10 && recents >= 10) {
    const heures = Math.round(youtube / (recents / 3));
    phrases.push(`${recents} textes YouTube reçus ces 3 dernières heures. À ce rythme, il reste environ ${heures > 1 ? `${heures} heures` : "une heure"}.`);
  }
  if (!attente) phrases.push("Aucune vidéo en attente. Colle un lien à gauche pour en ajouter.");
  ecrire($("b-infos"), phrases.join(" "));
  $("b-gerer").parentElement.hidden = attente < 2;
  const compte = new Map();
  for (const t of textes) compte.set(t.chaine || "Sans chaîne", (compte.get(t.chaine || "Sans chaîne") || 0) + 1);
  const chaines = [...compte].map(([nom, nombre]) => ({ nom, nombre })).sort((a, b) => b.nombre - a.nombre).slice(0, 12);
  document.querySelector("#bord h3").hidden = !chaines.length;
  synchroniser($("b-chaines"), chaines, "nom", ({ nom }) => {
    const li = creer("li"), bouton = creer("button");
    bouton.append(creer("span", "duree"), creer("span", "nom", nom));
    bouton.title = "Voir ces textes dans la liste de gauche";
    bouton.onclick = () => {
      $("filtre").value = nom === "Sans chaîne" ? "" : nom;
      montrerEnregistres();
      onglet("textes");
      $("p-textes").scrollTop = 0;
    };
    li.append(bouton);
    return li;
  }, (li, { nombre }) => ecrire(li.firstChild.firstChild, String(nombre)));
}

// --- Dossier des textes ------------------------------------------------------------

function montrerDossier() {
  ecrire($("dossier"), etat.dossier.split("\\").filter(Boolean).slice(-2).join("\\"));
  $("dossier").title = `Ouvrir ${etat.dossier}`;
  if (etat.dossier_absent) ecrire($("d-message"), "Dossier introuvable. Rebranche le disque ou choisis un autre dossier. L'attente reprendra ensuite.");
  else if ($("d-message").textContent.startsWith("Dossier introuvable")) ecrire($("d-message"), "");
}

async function changerDossier() {
  const avant = etat.dossier, erreur = await api.choisir_dossier();
  await rafraichir();
  if (erreur) ecrire($("d-message"), erreur);
  else if (etat.dossier !== avant) {
    ecrire($("d-message"), "Les prochains textes iront ici. Les anciens restent dans l'ancien dossier.");
    if (!$("transcript").hidden) allerAccueil();
  }
}

// --- Onglets du panneau ----------------------------------------------------------

function onglet(nom) {
  for (const id of ["file", "textes"]) {
    $(`p-${id}`).hidden = id !== nom;
    $(`o-${id}`).setAttribute("aria-pressed", String(id === nom));
  }
}

// --- Vidéos en cours --------------------------------------------------------

function fabriquerTache(tache) {
  const li = creer("li");
  const retirer = creer("button", "t-retirer", "×");
  retirer.title = "Retirer de la liste";
  retirer.setAttribute("aria-label", "Retirer de la liste");
  retirer.onclick = () => agir("retirer", tache.cle);
  li.append(creer("p", "t-nom"), retirer, creer("p", "t-etat"), creer("progress"), creer("div", "t-actions"));
  return li;
}

function majTache(li, tache) {
  const [nom, , ligne, barre, actions] = li.children;
  const part = tache.part ? `, ${Math.round(tache.part * 100)}\u00a0%` : "";
  li.className = tache.etat;
  ecrire(nom, nomTache(tache));
  // « En attente » se lit déjà dans le titre de la liste : inutile de le répéter à chaque ligne.
  ecrire(ligne, tache.etat === "attente" ? NOMS[tache.genre] : `${NOMS[tache.genre]} : ` + {
    cours: tache.message + part,
    echec: tache.message,
    existe: "déjà enregistrée. Remplacer son fichier ?",
  }[tache.etat]);
  barre.hidden = tache.part === null;
  barre.value = tache.part || 0;
  const bouton = { echec: "Réessayer", existe: "Remplacer" }[tache.etat] || "";
  if ((actions.textContent || "") !== bouton) {
    actions.replaceChildren();
    if (bouton) {
      const b = creer("button", "", bouton);
      b.onclick = () => agir("relancer", tache.cle);
      actions.append(b);
    }
  }
}

/** En cours, puis les prochaines en attente ; le reste est résumé en une ligne. */
function montrerTaches() {
  const de = (...etats) => etat.taches.filter((t) => etats.includes(t.etat));
  const attente = de("attente"), echecs = de("echec"), actives = de("cours", "existe");
  const nombre = attente.length + actives.length;
  ecrire($("n-file"), nombre ? String(nombre) : "");
  $("rien").hidden = etat.taches.length > 0;
  $("t-entete").hidden = !nombre;
  $("gerer").hidden = attente.length < 2;
  synchroniser($("taches"), [...actives, ...attente.slice(0, ATTENTE_VISIBLE)], "cle", fabriquerTache, majTache);
  const cachees = attente.length - ATTENTE_VISIBLE;
  $("reste").hidden = cachees <= 0;
  ecrire($("reste"), `Et ${pluriel(cachees, "autre")} en attente.`);
  $("echecs").hidden = !echecs.length;
  ecrire($("titre-echecs"), echecs.length > 1 ? `Échecs (${echecs.length})` : "Échec");
  $("echecs").querySelector(".actions").hidden = echecs.length < 2;
  synchroniser($("taches-echec"), echecs, "cle", fabriquerTache, majTache);
}

async function agir(action, ...details) {
  await api[action](...details);
  await rafraichir();
}

// --- Transcripts enregistrés --------------------------------------------------

function dateLisible(date) {
  if (!/^\d{4}-\d\d-\d\d$/.test(date)) return "date inconnue";
  return new Date(date + "T12:00").toLocaleDateString("fr", { day: "numeric", month: "long", year: "numeric" });
}

const sansAccent = (texte) => texte.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

/** Écrit le texte en marquant les mots cherchés, sans tenir compte des accents. */
function surligner(element, texte, mots) {
  const repere = JSON.stringify([texte, mots]);
  if (element.repere === repere) return;
  element.repere = repere;
  let simple = "";
  const origine = []; // position, dans le vrai texte, de chaque caractère du texte simplifié
  for (let i = 0; i < texte.length; i++) {
    const lettre = sansAccent(texte[i]);
    for (let k = 0; k < lettre.length; k++) origine.push(i);
    simple += lettre;
  }
  const marques = new Set();
  for (const mot of mots) {
    for (let ou = simple.indexOf(mot); ou >= 0; ou = simple.indexOf(mot, ou + mot.length)) {
      for (let k = 0; k < mot.length; k++) marques.add(origine[ou + k]);
    }
  }
  const morceaux = [];
  for (let i = 0, debut = 0; i < texte.length; i++) {
    if (i + 1 < texte.length && marques.has(i) === marques.has(i + 1)) continue;
    const bout = texte.slice(debut, i + 1);
    morceaux.push(marques.has(i) ? creer("mark", "", bout) : bout);
    debut = i + 1;
  }
  element.replaceChildren(...morceaux);
}

function montrerEnregistres() {
  const mots = sansAccent($("filtre").value).split(/\s+/).filter(Boolean);
  const tous = etat.bibliotheque;
  const visibles = tous.filter((t) => mots.every((m) => sansAccent(`${t.titre} ${t.chaine}`).includes(m)));
  ecrire($("n-textes"), tous.length ? String(tous.length) : "");
  $("filtre").parentElement.hidden = tous.length < 6 && !$("filtre").value;
  ecrire($("trouves"), mots.length && visibles.length ? `${pluriel(visibles.length, "texte")} sur ${tous.length}` : "");
  $("aucun").hidden = visibles.length > 0;
  ecrire($("aucun"), tous.length ? "Aucun titre ne correspond." : "Les textes récupérés s'afficheront ici.");
  synchroniser($("enregistres"), visibles, "fichier", (t) => {
    const li = creer("li"), bouton = creer("button");
    bouton.append(creer("span", "e-nom"), creer("span", "e-infos"));
    bouton.onclick = () => ouvrir(t.fichier);
    li.append(bouton);
    return li;
  }, (li, t) => {
    const [nom, infos] = li.firstChild.children;
    surligner(nom, t.titre, mots);
    surligner(infos, `${t.nouveau ? "Nouveau. " : ""}${t.chaine}, ${dateLisible(t.date)}`, mots);
    li.firstChild.setAttribute("aria-current", String(t.fichier === ouvert));
  });
}

function origineLisible(langue) {
  const [, code, origine] = langue.match(/^(\S+)\s*(?:\((.*)\))?/) || [];
  let nom = "langue inconnue";
  try { nom = langues.of(code === "inconnue" ? "" : code); } catch { /* code inconnu */ }
  const genre = {
    manuel: "Sous-titres écrits à la main",
    automatique: "Sous-titres automatiques",
    "sous-titres de la publication": "Sous-titres de la publication",
    "automatique, transcrit sur ce PC": "Transcription automatique faite sur ce PC",
  }[origine] || "Texte";
  return `${genre}, ${nom}.`;
}

async function ouvrir(fichier) {
  const contenu = await api.lire(fichier);
  const fiche = etat.bibliotheque.find((t) => t.fichier === fichier);
  if (contenu === null || !fiche) return;
  ouvert = fichier;
  $("t-titre").textContent = fiche.titre;
  $("t-infos").textContent = `${fiche.chaine}, ${dateLisible(fiche.date)}. ${origineLisible(fiche.langue)}`;
  $("t-message").textContent = "";
  $("t-video").hidden = !fiche.cle;
  const lignes = contenu.replace(/\r/g, "").replace(/^(?:\S[^\n:]{0,20}:.*\n)+\n?/, "").split("\n").filter((l) => l.trim());
  $("t-texte").replaceChildren(...lignes.map((ligne) => {
    const morceaux = ligne.match(/^\[(\d+):(\d\d)\]\s*(.*)$/);
    if (!morceaux) return creer("p", "seul", ligne);
    const p = creer("p"), minutes = creer("button", "", `${morceaux[1]}:${morceaux[2]}`);
    minutes.title = "Voir la vidéo à ce moment";
    minutes.onclick = () => voirVideo(morceaux[1] * 60 + Number(morceaux[2]));
    p.append(minutes, creer("span", "", morceaux[3]));
    return p;
  }));
  afficher("transcript");
  montrerEnregistres();
}

async function voirVideo(secondes) {
  $("t-message").textContent = (await api.voir_video(ouvert, secondes)) || "";
}

async function copier() {
  const texte = await api.lire(ouvert);
  const zone = creer("textarea");
  zone.value = texte;
  document.body.append(zone);
  zone.select();
  const reussi = document.execCommand("copy");
  zone.remove();
  $("t-message").textContent = reussi ? "Texte copié." : "La copie a échoué.";
}

// --- Rafraîchissement ------------------------------------------------------------

function montrerDirect() {
  const active = etat.taches.find((t) => t.etat === "cours" && t.phrase);
  $("direct").hidden = !active;
  if (!active) return;
  ecrire($("direct-phrase"), active.phrase);
  ecrire($("direct-infos"), `${active.titre || active.lien.split("\\").pop()}, ${Math.round(active.part * 100)}\u00a0%`);
}

async function rafraichir() {
  const nouveau = await api.etat(version);
  if (!nouveau) return;
  // À l'ouverture, sans rien en cours, montrer directement les textes.
  if (version === -1 && !nouveau.taches.length && nouveau.bibliotheque.length) onglet("textes");
  etat = nouveau;
  version = nouveau.version;
  montrerTaches();
  $("pause").hidden = !(etat.pause_youtube && enAttente().some((t) => t.genre === "youtube"));
  if (etat.pause_youtube) {
    ecrire($("pause-texte"), "YouTube a bloqué ta connexion après trop de demandes. Reprise automatique à "
      + `${heureLisible(etat.pause_youtube)} si la fenêtre reste ouverte. Laisse le PC branché et le capot ouvert : il ne se mettra pas en veille tout seul.`);
  }
  montrerDossier();
  montrerFile();
  montrerBord();
  montrerEnregistres();
  montrerDirect();
}

async function boucle() {
  try { await rafraichir(); } finally { setTimeout(boucle, 500); }
}

// --- Démarrage ---------------------------------------------------------------------

let survol = 0;
function depot(visible) { $("depot").hidden = !visible; }

window.addEventListener("pywebviewready", () => {
  api = window.pywebview.api;
  $("saisie").addEventListener("submit", lancer);
  $("liens").addEventListener("input", analyser);
  $("liens").addEventListener("paste", () => setTimeout(() => {
    // Après un collage, passer à la ligne : le lien suivant ne se colle pas au premier.
    const zone = $("liens");
    if (zone.selectionEnd === zone.value.length && !/\n$/.test(zone.value)) {
      zone.value += "\n";
      analyser();
    }
  }));
  $("liens").addEventListener("keydown", (e) => { if (e.key === "Enter" && e.ctrlKey) lancer(e); });
  $("fichiers").onclick = async () => { montrerRefus(await api.choisir_fichiers()); onglet("file"); rafraichir(); };
  $("tout-relancer").onclick = () => agir("relancer_echecs");
  $("gerer").onclick = $("b-gerer").onclick = ouvrirFile;
  $("accueil-lien").onclick = allerAccueil;
  $("d-changer").onclick = changerDossier;
  $("f-devant").onclick = () => agirFile("passer_devant");
  $("f-retirer").onclick = () => agirFile("retirer_attente");
  $("f-fermer").onclick = allerAccueil;
  $("f-tout").onclick = () => {
    const lignes = lignesFile(""), valeur = !lignes.every((c) => c.checked);
    for (const coche of lignes) coche.checked = valeur;
    compterFile();
  };
  $("f-filtre").addEventListener("input", montrerFile);
  $("f-liste").addEventListener("change", compterFile);
  $("oublier").onclick = () => agir("retirer_tout", "echec");
  $("reprendre").onclick = () => agir("reprendre_youtube");
  $("c-valider").onclick = validerChoix;
  $("c-annuler").onclick = quitterChoix;
  $("c-tout").onclick = toutCocher;
  $("c-filtre").addEventListener("input", filtrerChoix);
  $("c-groupes").addEventListener("change", compterChoix);
  $("dossier").onclick = () => api.ouvrir_dossier();
  $("filtre").addEventListener("input", () => { montrerEnregistres(); $("p-textes").scrollTop = 0; });
  $("o-file").onclick = () => onglet("file");
  $("o-textes").onclick = () => onglet("textes");
  $("t-copier").onclick = copier;
  $("t-video").onclick = () => voirVideo(0);
  $("t-fichier").onclick = () => api.ouvrir_fichier(ouvert);
  boucle();
});

const aDesFichiers = (e) => e.dataTransfer && [...e.dataTransfer.types].includes("Files");
document.addEventListener("dragenter", (e) => { if (aDesFichiers(e)) { survol++; depot(true); } });
document.addEventListener("dragleave", (e) => { if (aDesFichiers(e) && --survol <= 0) { survol = 0; depot(false); } });
document.addEventListener("dragover", (e) => { if (aDesFichiers(e)) e.preventDefault(); });
document.addEventListener("drop", () => { survol = 0; depot(false); });
// Le menu du clic droit ne sert que pour copier et coller.
document.addEventListener("contextmenu", (e) => {
  if (!e.target.closest("textarea, input") && !String(getSelection())) e.preventDefault();
});
