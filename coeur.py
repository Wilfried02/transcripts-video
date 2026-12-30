"""Lecture des liens, nom des fichiers et format du texte. Aucun accès à internet ici."""

import html
import os
import re
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

# En exécutable, les fichiers du programme sont dans `_internal`, et ce qui est lourd ou
# personnel (modèles, réglages, textes) reste à côté du .exe.
EXECUTABLE = getattr(sys, "frozen", False)
RESSOURCES = Path(__file__).resolve().parent
PROGRAMME = Path(sys.executable).resolve().parent if EXECUTABLE else RESSOURCES

SECONDES_PAR_PARAGRAPHE = 30
LONGUEUR_MAX_NOM = 120
LONGUEUR_MAX_CHAINE = 40
LONGUEUR_MAX_TITRE = 200

HOTES_YOUTUBE = {"youtube.com", "m.youtube.com", "music.youtube.com", "youtube-nocookie.com"}
HOTES_X = {"x.com", "twitter.com", "mobile.twitter.com", "mobile.x.com", "m.twitter.com"}
HOTES_LINKEDIN = {"linkedin.com"}
HOTES_RACCOURCIS = {"t.co", "lnkd.in", "bit.ly"}
FORMES_AVEC_ID = {"shorts", "live", "embed", "v"}
ONGLETS = {"videos", "shorts", "streams"}  # parties d'une chaîne que l'on peut demander seules
ID_YOUTUBE = re.compile(r"[A-Za-z0-9_-]{11}")
EXTENSIONS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".wmv", ".flv", ".ts", ".3gp",
              ".mp3", ".m4a", ".wav", ".aac", ".ogg", ".opus", ".flac", ".wma"}

NOMS_DES_GENRES = {"youtube": "YouTube", "x": "X", "linkedin": "LinkedIn", "fichier": "Fichier du PC"}


class Echec(Exception):
    """Échec dont le message, en français, est montré tel quel à l'utilisateur."""


class LienInvalide(ValueError):
    """Le texte ne désigne pas une vidéo prise en charge ; le message dit pourquoi."""


@dataclass(frozen=True)
class Source:
    """Une vidéo à traiter. `cle` est la même pour toutes les écritures d'un même lien."""
    genre: str  # youtube, x, linkedin ou fichier
    cle: str
    lien: str  # adresse complète, ou chemin du fichier

    @property
    def numero(self):
        """Partie courte qui distingue deux vidéos de même titre."""
        if self.genre == "fichier":
            return Path(self.lien).parent.name
        return self.cle.split(":", 1)[1].replace("/", "-")


@dataclass(frozen=True)
class Page:
    """Une adresse qui mène à plusieurs vidéos."""
    genre: str  # chaine, playlist ou page
    cle: str
    lien: str


@dataclass
class Video:
    """Ce qu'on sait d'une vidéo et de son texte."""
    source: Source
    titre: str
    chaine: str
    date: str | None  # AAAA-MM-JJ, ou None si elle n'est pas connue
    langue: str | None
    origine: str  # manuel, automatique…


# --- Liens -----------------------------------------------------------------

def _lire_playlist(url):
    liste = parse_qs(url.query).get("list", [""])[0]
    if liste in ("WL", "LL"):
        raise LienInvalide("liste personnelle : elle n'est visible que par toi, une fois connecté")
    if liste.startswith("RD"):
        raise LienInvalide("mix automatique de YouTube : il est sans fin et différent pour chacun")
    if not re.fullmatch(r"[\w-]{10,}", liste):
        raise LienInvalide("lien de playlist incomplet ou mal copié")
    return Page("playlist", f"playlist:{liste}", f"https://www.youtube.com/playlist?list={liste}")


def _lire_chaine(morceaux):
    """La chaîne désignée par ces morceaux d'adresse, ou None."""
    if morceaux and re.fullmatch(r"@[^@]+", unquote(morceaux[0])):
        base, reste = morceaux[0], morceaux[1:]
    elif len(morceaux) > 1 and morceaux[0].lower() in ("channel", "c", "user"):
        base, reste = f"{morceaux[0].lower()}/{morceaux[1]}", morceaux[2:]
    else:
        return None
    onglet = reste[0].lower() if reste and reste[0].lower() in ONGLETS else ""
    chemin = f"{base}/{onglet}" if onglet else base
    return Page("chaine", f"chaine:{chemin}", f"https://www.youtube.com/{chemin}")


def _lire_youtube(url, morceaux, hote):
    premier = morceaux[0].lower() if morceaux else ""
    if hote != "youtu.be":
        if premier == "playlist" or [m.lower() for m in morceaux[:2]] == ["embed", "videoseries"]:
            return _lire_playlist(url)
        if chaine := _lire_chaine(morceaux):
            return chaine
    if hote == "youtu.be":
        candidat = morceaux[0] if morceaux else ""
    elif premier == "watch":
        candidat = parse_qs(url.query).get("v", [""])[0]
    elif premier in FORMES_AVEC_ID and len(morceaux) > 1:
        candidat = morceaux[1]
    else:
        raise LienInvalide("lien YouTube, mais pas celui d'une vidéo, d'une chaîne ou d'une playlist")
    if not ID_YOUTUBE.fullmatch(candidat):
        raise LienInvalide("lien de vidéo incomplet ou mal copié")
    return Source("youtube", f"youtube:{candidat}", f"https://www.youtube.com/watch?v={candidat}")


def _lire_x(morceaux):
    chemin = "/".join(morceaux)
    direct = re.match(r"i/(broadcasts|spaces)/(\w+)", chemin)
    if direct:
        return Source("x", f"x:{direct[2]}", f"https://x.com/i/{direct[1]}/{direct[2]}")
    message = re.match(r"(i/web|i|\w+)/status(?:es)?/(\d+)(?:/video/(\d+))?", chemin)
    if not message:
        raise LienInvalide("lien X, mais pas celui d'une publication. X ne montre la liste des "
                           "publications d'un compte qu'aux personnes connectées")
    auteur, numero, rang = message.groups()
    suite = f"/video/{rang}" if rang else ""
    # Sans auteur connu, X accepte n'importe quel nom : « i » est la forme officielle.
    auteur = "i" if auteur.startswith("i/") else auteur
    return Source("x", f"x:{numero}" + (f"/{rang}" if rang else ""),
                  f"https://x.com/{auteur}/status/{numero}{suite}")


def _lire_linkedin(url, morceaux):
    chemin = unquote("/".join(morceaux))
    numero = (re.match(r"posts/[^/]+-(\d{15,})-\w{4}$", chemin)
              or re.match(r"feed/update/urn:li:activity:(\d{15,})$", chemin))
    if not numero:
        raise LienInvalide("lien LinkedIn non reconnu : dans le menu « … » de la publication, "
                           "choisis « Copier le lien vers le post »")
    return Source("linkedin", f"linkedin:{numero[1]}", f"https://www.linkedin.com/{chemin}")


def lire_fichier(chemin):
    chemin = Path(str(chemin).strip().strip('"'))
    if chemin.suffix.lower() not in EXTENSIONS:
        raise LienInvalide("ce fichier n'est ni une vidéo ni un son")
    if not chemin.is_file():
        raise LienInvalide("fichier introuvable sur ce PC")
    chemin = chemin.resolve()
    return Source("fichier", f"fichier:{os.path.normcase(chemin)}", str(chemin))


def lire_lien(texte):
    """Reconnaît une vidéo (`Source`) ou une adresse qui mène à plusieurs vidéos (`Page`)."""
    texte = texte.strip()
    if re.match(r'"?([A-Za-z]:[\\/]|\\\\)', texte):
        return lire_fichier(texte)
    texte = texte.strip("<>\"'()[],;")
    complet = re.match(r"https?://", texte, re.IGNORECASE)
    if not complet:
        texte = "https://" + texte
    try:
        url = urlsplit(texte)
        hote = (url.hostname or "").lower().removeprefix("www.")
    except ValueError:
        raise LienInvalide("ce n'est pas un lien de vidéo") from None
    morceaux = [m for m in url.path.split("/") if m]
    if hote in HOTES_YOUTUBE or hote == "youtu.be":
        return _lire_youtube(url, morceaux, hote)
    if hote in HOTES_X:
        return _lire_x(morceaux)
    if hote in HOTES_LINKEDIN or hote.endswith(".linkedin.com"):
        return _lire_linkedin(url, morceaux)
    if hote in HOTES_RACCOURCIS:
        raise LienInvalide("lien raccourci : ouvre-le, puis copie l'adresse complète de la page")
    if complet and "." in hote:
        # N'importe quelle page web : on y cherchera des liens de vidéos.
        return Page("page", f"page:{texte}", texte)
    raise LienInvalide("ce n'est pas un lien de vidéo, de chaîne ou de page web")


def lire_source(texte):
    """Comme `lire_lien`, mais n'accepte qu'une vidéo."""
    source = lire_lien(texte)
    if isinstance(source, Page):
        raise LienInvalide("ce lien mène à une page, pas à une vidéo")
    return source


def _morceaux_de_ligne(ligne):
    """Sépare les liens d'une ligne, même collés l'un à l'autre."""
    ligne = ligne.strip()
    if re.match(r'"?([A-Za-z]:[\\/]|\\\\)', ligne):
        return [ligne]  # un chemin de fichier peut contenir des espaces
    morceaux = [m for m in re.split(r"\s+|(?=https?://)", ligne, flags=re.IGNORECASE) if m]
    liens = [m for m in morceaux
             if re.match(r"\W*(https?://|(www\.|m\.)?(youtube|youtu|x|twitter|linkedin)\.(com|be)/)",
                         m, re.IGNORECASE)]
    # Une ligne sans rien qui ressemble à un lien est gardée entière, pour la signaler.
    return liens or ([ligne] if ligne else [])


def lire_saisie(texte):
    """Renvoie (vidéos, pages, [(texte refusé, raison)]), sans doublon."""
    sources, pages, refus = {}, {}, []
    for ligne in texte.splitlines():
        for morceau in _morceaux_de_ligne(ligne):
            try:
                lien = lire_lien(morceau)
            except LienInvalide as erreur:
                refus.append((morceau, str(erreur)))
            else:
                (pages if isinstance(lien, Page) else sources).setdefault(lien.cle, lien)
    return list(sources.values()), list(pages.values()), refus


# --- Nom de fichier --------------------------------------------------------

def nettoyer(texte):
    """Enlève ce que Windows refuse dans un nom de fichier."""
    texte = re.sub(r"[/\\|]", "-", texte)
    texte = re.sub(r'[<>:"?*\s]', " ", texte)
    # Caractères de contrôle ou invisibles (retour à la ligne, sens d'écriture…).
    texte = "".join(c for c in texte if not unicodedata.category(c).startswith("C"))
    return re.sub(r" +", " ", texte).strip(" .")


def nom_fichier(video, suffixe=""):
    """`AAAA-MM-JJ - chaîne - titre.txt`, 120 caractères au plus, extension comprise."""
    chaine = nettoyer(video.chaine)[:LONGUEUR_MAX_CHAINE].strip(" .") or "chaîne inconnue"
    debut = f"{video.date or 'date inconnue'} - {chaine} - "
    fin = f"{suffixe}.txt"
    place = LONGUEUR_MAX_NOM - len(debut) - len(fin)
    titre = nettoyer(video.titre)[:place].strip(" .") or nettoyer(video.source.numero)
    return debut + titre + fin


# --- Format du texte -------------------------------------------------------

def minutage(secondes):
    """[MM:SS]. Après une heure les minutes continuent : 1 h 15 min 30 s donne [75:30]."""
    minutes, reste = divmod(int(secondes), 60)
    return f"[{minutes:02d}:{reste:02d}]"


def paragraphes(morceaux):
    """Regroupe les sous-titres [(début en secondes, texte)] par blocs d'environ 30 s."""
    blocs = []
    for debut, texte in morceaux:
        texte = re.sub(r"\s*[\r\n]+\s*", " ", texte).strip()
        if not texte:
            continue
        if not blocs or debut - blocs[-1][0] >= SECONDES_PAR_PARAGRAPHE:
            blocs.append((debut, []))
        blocs[-1][1].append(texte)
    return [f"{minutage(debut)} {' '.join(textes)}" for debut, textes in blocs]


def composer(video, morceaux):
    """Texte complet du fichier, ou chaîne vide s'il n'y a aucune parole."""
    lignes = paragraphes(morceaux)
    if not lignes:
        return ""
    entete = [
        f"Titre : {' '.join(video.titre.split())}",
        f"Chaîne : {' '.join(video.chaine.split())}",
        f"Date de la vidéo : {video.date or 'inconnue'}",
        f"Lien : {video.source.lien}",
        f"Langue : {video.langue or 'inconnue'} ({video.origine})",
    ]
    return "\n".join(entete + [""] + lignes) + "\n"


def lire_vtt(contenu):
    """Sous-titres au format WebVTT -> [(début en secondes, texte)]."""
    morceaux = []
    for bloc in re.split(r"\n\s*\n", contenu.replace("\r\n", "\n")):
        lignes = bloc.strip().split("\n")
        for rang, ligne in enumerate(lignes):
            temps = re.match(r"(?:(\d+):)?(\d\d):(\d\d)[.,](\d{3})\s+-->", ligne.strip())
            if temps:
                h, m, s, ms = (int(t or 0) for t in temps.groups())
                texte = html.unescape(re.sub(r"<[^>]*>", "", "\n".join(lignes[rang + 1:]))).strip()
                if texte:
                    morceaux.append((h * 3600 + m * 60 + s + ms / 1000, texte))
                break
    return morceaux


MOTS_COURANTS = {
    "fr": {"le", "la", "les", "des", "est", "et", "vous", "que", "pour", "dans", "une", "pas", "je", "sur"},
    "en": {"the", "and", "is", "you", "of", "to", "that", "in", "it", "for", "this", "we", "are", "with"},
}


def deviner_langue(morceaux):
    """« fr » ou « en » si les mots les plus courants le montrent nettement, sinon None."""
    mots = re.findall(r"[a-zà-ÿ]+", " ".join(texte for _, texte in morceaux).lower())
    scores = {code: sum(mot in liste for mot in mots) for code, liste in MOTS_COURANTS.items()}
    meilleur, autre = sorted(scores, key=scores.get, reverse=True)
    net = scores[meilleur] >= 0.12 * len(mots) and scores[meilleur] >= 3 * scores[autre]
    return meilleur if mots and net else None


# --- Fichiers --------------------------------------------------------------

def lire_entete(chemin):
    """Les lignes `Titre :`, `Chaîne :`… d'un fichier, sous forme de dictionnaire."""
    with open(chemin, encoding="utf-8-sig", errors="replace") as fichier:
        debut = fichier.read(3000)
    champs = {}
    for ligne in debut.split("\n")[:8]:
        champ = re.match(r"(Titre|Chaîne|Date de la vidéo|Lien|Langue)\s*:\s*(.*\S)", ligne)
        if champ:
            champs.setdefault(champ[1], champ[2])
    return champs


def cle_du_lien(lien):
    """Clé de la vidéo d'un transcript déjà enregistré, même si sa vidéo a été déplacée."""
    if re.match(r"[A-Za-z]:[\\/]|\\\\", lien):
        return f"fichier:{os.path.normcase(lien)}"
    try:
        return lire_source(lien).cle
    except LienInvalide:
        return None


def ecrire(chemin, texte, remplacer=False):
    """Écrit d'un seul coup : jamais de fichier à moitié rempli, ni d'écrasement par erreur."""
    chemin = Path(chemin)
    if chemin.exists() and not remplacer:
        raise FileExistsError(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    provisoire = chemin.with_name(chemin.name + ".tmp")
    try:
        provisoire.write_text(texte, encoding="utf-8", newline="\n")
        os.replace(provisoire, chemin)
    finally:
        provisoire.unlink(missing_ok=True)
