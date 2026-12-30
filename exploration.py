"""Liste les vidéos d'une chaîne, d'une playlist ou d'une page web, sans rien télécharger."""

import html
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

import requests
import yt_dlp

import coeur
from coeur import Echec
from recuperation import SessionPatiente, _JournalYtDlp, _d_apres_message, _options

TAILLE_MAX_PAGE = 15_000_000  # octets

VIDE = "aucune vidéo publique ici."
SANS_LIEN = ("aucun lien de vidéo YouTube, X ou LinkedIn dans cette page. Certaines pages ne les "
             "affichent qu'après connexion ou en défilant : le programme ne peut pas les voir.")
# Titres que YouTube donne aux vidéos d'une playlist qu'on ne peut plus voir.
DISPARUES = {"[private video]", "[deleted video]", "[vidéo privée]", "[vidéo supprimée]"}
LIEN_DANS_LE_TEXTE = re.compile(
    r"""(?:https?:)?//(?:[\w-]+\.)*(?:youtube(?:-nocookie)?\.com|youtu\.be|x\.com|twitter\.com|linkedin\.com)"""
    r"""/[^\s"'<>\\)\]]+""", re.IGNORECASE)


@dataclass
class Trouvee:
    """Une vidéo de la liste. `empeche` dit pourquoi elle ne peut pas être récupérée."""
    source: coeur.Source
    titre: str = ""
    duree: int | None = None  # secondes
    empeche: str = ""


@dataclass
class Groupe:
    titre: str
    videos: list = field(default_factory=list)


def lister(page, suivi=lambda nombre: None):
    """Renvoie (titre de la page, groupes de vidéos). `suivi` reçoit le nombre déjà trouvé."""
    titre, groupes = (_page_web if page.genre == "page" else _youtube)(page, suivi)
    vues = set()
    for groupe in groupes:
        # Une même vidéo peut apparaître plusieurs fois (deux onglets, deux liens).
        groupe.videos = [v for v in groupe.videos if not (v.source.cle in vues or vues.add(v.source.cle))]
    groupes = [g for g in groupes if g.videos]
    if not groupes:
        raise Echec(SANS_LIEN if page.genre == "page" else VIDE)
    return titre, groupes


# --- YouTube ----------------------------------------------------------------------

def _empechement(element):
    if element.get("live_status") == "is_upcoming":
        return "pas encore diffusée"
    if element.get("live_status") == "is_live":
        return "direct en cours"
    if element.get("availability") in ("subscriber_only", "premium_only"):
        return "réservée aux membres payants"
    if (element.get("title") or "").lower() in DISPARUES or element.get("availability") == "private":
        return "privée ou supprimée"
    return ""


def regrouper(infos, suivi=lambda nombre: None):
    """Range les vidéos par onglet : une chaîne en a jusqu'à trois, une playlist un seul."""
    groupes, total = [], 0

    def parcourir(liste):
        nonlocal total
        groupe = Groupe((liste.get("title") or "").rpartition(" - ")[2])
        groupes.append(groupe)
        for element in liste.get("entries") or []:
            if not element:
                continue
            if element.get("entries") is not None:
                parcourir(element)
            elif coeur.ID_YOUTUBE.fullmatch(element.get("id") or ""):
                groupe.videos.append(Trouvee(
                    coeur.lire_source(f"https://youtu.be/{element['id']}"), element.get("title") or "",
                    element.get("duration"), _empechement(element)))
                total += 1
                suivi(total)

    parcourir(infos)
    return groupes


def _youtube(page, suivi):
    journal = _JournalYtDlp()
    # Sans « fr », YouTube traduirait en anglais les titres des chaînes françaises.
    options = _options(journal, skip_download=True, extractor_args={"youtube": {"lang": ["fr"]}})
    suivi(0)
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            infos = ydl.extract_info(page.lien, download=False, process=False)
            groupes = regrouper(infos, suivi)
    except yt_dlp.utils.DownloadError as erreur:
        message = str(erreur)
        if "does not have a" in message:
            raise Echec("cette chaîne n'a pas cet onglet, ou il est vide.") from erreur
        if "HTTP Error 404" in message:
            raise Echec("page introuvable : supprimée, ou lien faux.") from erreur
        raise
    if not any(g.videos for g in groupes) and journal.messages:
        raise _d_apres_message(" ".join(journal.messages)) or Echec(VIDE)
    titre = infos.get("title") or ""
    if page.genre == "chaine":
        titre = infos.get("channel") or titre
    return titre or page.lien, groupes


# --- N'importe quelle page web ------------------------------------------------------

class _Lecteur(HTMLParser):
    """Relève le titre de la page, ses liens et le texte sur lequel on clique."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.titre, self.liens = "", []  # liens : [adresse, texte]
        self._dans_titre, self._dans_lien = False, False

    def handle_starttag(self, balise, attributs):
        attributs = dict(attributs)
        if balise == "title" and not self.titre:
            self._dans_titre = True
        elif balise in ("a", "iframe"):
            self.liens.append([attributs.get("href") or attributs.get("src") or attributs.get("data-src") or "",
                               attributs.get("title") or ""])
            self._dans_lien = balise == "a"

    def handle_endtag(self, balise):
        if balise == "title":
            self._dans_titre = False
        elif balise == "a":
            self._dans_lien = False

    def handle_data(self, texte):
        if self._dans_titre:
            self.titre += texte
        elif self._dans_lien:
            self.liens[-1][1] += " " + texte


def extraire(texte):
    """Renvoie (titre de la page, vidéos trouvées dans son code), dans l'ordre d'apparition."""
    lecteur = _Lecteur()
    lecteur.feed(texte)
    # Les liens peuvent aussi être rangés dans un script, où « / » s'écrit « \\/ ».
    brut = html.unescape(texte.replace("\\/", "/").replace("\\u002F", "/").replace("\\u0026", "&"))
    videos = {}
    for adresse, intitule in [*lecteur.liens, *((lien, "") for lien in LIEN_DANS_LE_TEXTE.findall(brut))]:
        adresse = "https:" + adresse if adresse.startswith("//") else adresse
        if not adresse.lower().startswith(("http://", "https://")):
            continue
        try:
            source = coeur.lire_source(adresse)
        except coeur.LienInvalide:
            continue
        trouvee = videos.setdefault(source.cle, Trouvee(source))
        intitule = " ".join(intitule.split())
        if not trouvee.titre and not intitule.lower().startswith(("http", "www.")):
            trouvee.titre = intitule[:coeur.LONGUEUR_MAX_TITRE]
    return " ".join(lecteur.titre.split()), list(videos.values())


def _page_web(page, suivi):
    suivi(0)
    with SessionPatiente() as session, session.get(page.lien, stream=True) as reponse:
        if reponse.status_code in (401, 403, 429, 999):
            raise Echec(f"ce site refuse d'être lu par un programme (réponse {reponse.status_code}).")
        if reponse.status_code in (404, 410):
            raise Echec("page introuvable : supprimée, ou lien faux.")
        if not reponse.ok:
            raise Echec(f"le site a répondu par une erreur ({reponse.status_code}).")
        genre = reponse.headers.get("Content-Type", "").lower()
        if genre and not any(g in genre for g in ("html", "text", "xml", "json")):
            raise Echec("ce lien mène à un fichier, pas à une page web.")
        contenu = b""
        for bloc in reponse.iter_content(64 * 1024):
            contenu += bloc
            suivi(0)  # permet d'annuler pendant une lecture lente
            if len(contenu) > TAILLE_MAX_PAGE:
                break
        codage = reponse.encoding if "charset" in genre else "utf-8"
    titre, videos = extraire(contenu.decode(codage or "utf-8", errors="replace"))
    return titre or page.lien, [Groupe("", videos)]
