"""Récupération du texte d'une vidéo : YouTube, X, LinkedIn ou fichier du PC."""

import datetime
import itertools
import re
import tempfile
import time
from pathlib import Path
from xml.etree.ElementTree import ParseError

import requests
import yt_dlp
import youtube_transcript_api as yta
from yt_dlp.networking.exceptions import HTTPError, TransportError

import coeur
import vocal
from coeur import Echec

# Délais larges : la connexion peut être très lente (secondes : connexion, attente de données).
DELAIS = (60, 120)
ESSAIS = 3
PAUSE_ENTRE_ESSAIS = 4

HORS_LIGNE = "pas de connexion internet, ou connexion trop lente. Réessaie plus tard."
SANS_SOUS_TITRES = "cette vidéo n'a pas de sous-titres sur YouTube. Aucun fichier créé."
INDISPONIBLE = "vidéo introuvable : supprimée, ou lien faux."
PRIVEE = "vidéo privée : seul son auteur peut la voir."
ILLISIBLE = "le site a envoyé une réponse vide ou illisible. Réessaie plus tard."
SANS_VIDEO = "cette publication ne contient pas de vidéo."
LINKEDIN_FERME = ("aucune vidéo visible sans compte LinkedIn : la publication n'est pas publique, "
                  "a été supprimée, ou n'a pas de vidéo.")
SANS_PAROLE = "aucune parole trouvée dans cette vidéo. Aucun fichier créé."
BLOQUE = "YouTube limite les demandes venant de ta connexion."

# Morceaux des messages anglais des sites -> explication. Le premier trouvé gagne.
BLOCAGES = ("not a bot", "rate-limited", "captcha", "too many requests",
            "content isn't available, try again later")
RAISONS = [
    (("private",), PRIVEE),
    (("protected tweet",), "publication d'un compte privé."),
    (("confirm your age", "age-restricted", "inappropriate for some users", "nsfw"),
     "vidéo réservée aux adultes : le site demande de se connecter."),
    (("members-only", "join this channel", "members only"),
     "vidéo réservée aux membres payants de la chaîne."),
    (("live event will begin", "premieres in", "premiere will begin", "not started yet"),
     "la vidéo n'a pas encore commencé. Réessaie après sa diffusion."),
    (("no video could be found", "is not a video", "no video formats"), SANS_VIDEO),
    (("[linkedin]", "unable to extract"), LINKEDIN_FERME),
    (("in your country", "in your location"), "vidéo bloquée dans ton pays."),
    (("requires authentication", "login required", "only available for registered users"),
     "le site demande de se connecter pour voir cette vidéo."),
    (("unavailable", "removed", "terminated", "no longer available", "does not exist",
      "isn't available", "not available", "not found", "suspended"), INDISPONIBLE),
]


class Bloque(Echec):
    """YouTube limite les demandes : il faut attendre, pas insister."""


class Arret(Exception):
    """Lancée par `suivi` quand l'utilisateur retire la vidéo en cours."""


class PlusieursVideos(Exception):
    """La publication contient plusieurs vidéos ; `sources` en donne une par vidéo."""

    def __init__(self, sources):
        super().__init__(f"{len(sources)} vidéos")
        self.sources = sources


class SessionPatiente(requests.Session):
    """Session requests avec un délai par défaut (sans lui, l'attente serait sans fin)."""

    def request(self, *args, **kwargs):
        kwargs.setdefault("timeout", DELAIS)
        return super().request(*args, **kwargs)


class _JournalYtDlp:
    """Garde les messages de yt-dlp : ils disent pourquoi une vidéo est refusée."""

    def __init__(self):
        self.messages = []

    def debug(self, message):
        pass

    def warning(self, message):
        self.messages.append(message)

    error = warning


# --- Explication des erreurs -------------------------------------------------

def _causes(erreur):
    """L'erreur et toutes celles qui l'ont provoquée."""
    a_voir, vues = [erreur], []
    while a_voir:
        e = a_voir.pop(0)
        if not isinstance(e, BaseException) or e in vues:
            continue
        vues.append(e)
        exc_info = getattr(e, "exc_info", None) or (None, None)
        a_voir += [exc_info[1], getattr(e, "cause", None), e.__cause__, e.__context__]
    return vues


def _est_reseau(erreur):
    return any(isinstance(e, (requests.ConnectionError, requests.Timeout, TransportError,
                              requests.exceptions.ChunkedEncodingError))
               for e in _causes(erreur))


def _d_apres_message(message):
    """Échec correspondant à un message anglais, ou None s'il n'est pas connu."""
    message = message.lower().replace("’", "'")
    if any(extrait in message for extrait in BLOCAGES):
        return Bloque(BLOQUE)
    for extraits, explication in RAISONS:
        trouve = all if explication is LINKEDIN_FERME else any
        if trouve(extrait in message for extrait in extraits):
            return Echec(explication)
    return None


def _page_incomplete(erreur):
    """LinkedIn envoie parfois une page sans la vidéo, puis la bonne à la demande suivante."""
    return isinstance(erreur, yt_dlp.utils.YoutubeDLError) and "unable to extract" in str(erreur).lower()


def expliquer(erreur):
    """Transforme n'importe quelle erreur en `Echec`, avec une phrase française."""
    if isinstance(erreur, Echec):
        return erreur
    if _est_reseau(erreur):
        return Echec(HORS_LIGNE)
    if isinstance(erreur, (yta.RequestBlocked, yta.PoTokenRequired)):
        return Bloque(BLOQUE)
    if any(isinstance(e, HTTPError) and e.status == 429 for e in _causes(erreur)):
        return Bloque(BLOQUE)
    if isinstance(erreur, yta.AgeRestricted):
        return _d_apres_message("age-restricted")
    if isinstance(erreur, (yta.VideoUnavailable, yta.InvalidVideoId)):
        return Echec(INDISPONIBLE)
    if isinstance(erreur, (yta.TranscriptsDisabled, yta.NoTranscriptFound)):
        return Echec(SANS_SOUS_TITRES)
    if isinstance(erreur, yta.VideoUnplayable):
        raison = " ".join([erreur.reason or "", *erreur.sub_reasons]).strip()
        return _d_apres_message(raison) or Echec(f"YouTube refuse cette vidéo : {raison or 'sans raison'}")
    if isinstance(erreur, yta.YouTubeRequestFailed):
        return _d_apres_message(erreur.reason) or Echec(f"YouTube a répondu par une erreur : {erreur.reason}")
    if isinstance(erreur, (ParseError, yta.YouTubeDataUnparsable, yta.FailedToCreateConsentCookie)):
        return Echec(ILLISIBLE)
    if isinstance(erreur, PermissionError):
        return Echec("impossible d'écrire le fichier : il est peut-être ouvert dans un autre programme.")
    if isinstance(erreur, requests.RequestException):
        return Echec("adresse impossible à ouvrir : vérifie le lien.")
    if isinstance(erreur, OSError):
        return Echec(f"problème de fichier : {erreur.strerror or erreur}")
    if isinstance(erreur, yt_dlp.utils.YoutubeDLError):
        return _d_apres_message(str(erreur)) or Echec(f"le site a répondu par une erreur : {erreur}")
    return Echec(f"erreur imprévue ({type(erreur).__name__}) : {erreur}")


# --- YouTube : sous-titres seulement -------------------------------------------

def _base(code):
    return code.lower().split("-")[0]


def choisir_piste(pistes, langue_origine=None):
    """Manuels en français, puis en anglais, puis automatiques dans la langue parlée.

    YouTube double certaines vidéos en une vingtaine de langues et sous-titre chaque
    doublage : `langue_origine` permet de ne pas prendre une de ces traductions.
    """
    pistes = list(pistes)
    for voulue in ("fr", "en"):
        manuelles = [p for p in pistes if not p.is_generated and _base(p.language_code) == voulue]
        if manuelles:
            # « fr » avant « fr-CA » quand les deux existent.
            return min(manuelles, key=lambda p: len(p.language_code))

    automatiques = [p for p in pistes if p.is_generated]
    if len(automatiques) == 1:
        return automatiques[0]
    if automatiques:
        for piste in automatiques:
            if langue_origine and _base(piste.language_code) == _base(langue_origine):
                return piste
        raise Echec("plusieurs sous-titres automatiques, et YouTube ne dit pas lequel est "
                    "dans la langue d'origine. Aucun fichier créé. Réessaie plus tard.")

    if pistes:
        autres = ", ".join(sorted(p.language_code for p in pistes))
        raise Echec("pas de sous-titres en français, en anglais ni automatiques "
                    f"(seulement : {autres}). Aucun fichier créé.")
    raise Echec(SANS_SOUS_TITRES)


def langue_parlee(infos):
    """Langue de la piste audio que YouTube marque comme l'originale, si elle est connue."""
    audios = [f for f in infos.get("formats") or []
              if f.get("language") and (f.get("language_preference") or -1) > 0]
    if audios:
        return max(audios, key=lambda f: f["language_preference"])["language"]
    return infos.get("language")


def _options(journal, **autres):
    return {"quiet": True, "logger": journal, "cachedir": False, "socket_timeout": DELAIS[0],
            "extractor_retries": 1, **autres}


def lire_infos(source):
    """Titre d'origine, chaîne, date et langue parlée d'une vidéo YouTube, avec yt-dlp."""
    journal = _JournalYtDlp()
    options = _options(
        journal,
        skip_download=True,
        # Les formats vidéo ne servent pas : leur absence n'est pas une erreur ici.
        ignore_no_formats_error=True,
        extractor_args={"youtube": {"player_skip": ["js", "configs"]}})
    with yt_dlp.YoutubeDL(options) as ydl:
        infos = ydl.extract_info(source.lien, download=False, process=False)
    if not infos or not infos.get("title"):
        raise _d_apres_message(" ".join(journal.messages)) or Echec(ILLISIBLE)
    return infos


def _date(infos):
    brute = infos.get("upload_date") or infos.get("release_date") or ""
    return f"{brute[:4]}-{brute[4:6]}-{brute[6:]}" if len(brute) == 8 and brute.isdigit() else None


def _youtube(source, suivi):
    suivi("recherche des sous-titres")
    api = yta.YouTubeTranscriptApi(http_client=SessionPatiente())
    pistes = list(api.list(source.lien.rsplit("=", 1)[1]))
    suivi("lecture du titre et de la date")
    infos = lire_infos(source)
    for essai in range(2, ESSAIS + 1):
        if infos.get("formats"):
            break
        # Réponse incomplète, fréquente quand YouTube est très sollicité : il y manque la
        # langue parlée, et le titre peut être traduit.
        suivi(f"réponse incomplète de YouTube, essai {essai} sur {ESSAIS}")
        time.sleep(PAUSE_ENTRE_ESSAIS)
        infos = lire_infos(source)
    suivi("récupération du texte", titre=infos["title"])
    piste = choisir_piste(pistes, langue_parlee(infos))
    video = coeur.Video(
        source=source,
        titre=infos["title"],
        chaine=infos.get("channel") or infos.get("uploader") or "inconnue",
        date=_date(infos),
        langue=piste.language_code,
        origine="automatique" if piste.is_generated else "manuel")
    return video, [(m.start, m.text) for m in piste.fetch()]


# --- Transcription sur ce PC -----------------------------------------------------

def temps_restant(ecoule, part):
    """« encore environ 12 min », d'après la vitesse mesurée jusqu'ici."""
    if part < 0.03 or ecoule < 10:
        return ""  # trop tôt pour une estimation honnête
    minutes = round(ecoule * (1 - part) / part / 60)
    if minutes < 1:
        return ", encore moins d'une minute"
    duree = f"{minutes} min" if minutes < 60 else f"{minutes // 60} h {minutes % 60:02d}"
    return f", encore environ {duree}"


def _ecouter(media, suivi):
    if not vocal.modele_pret():
        vocal.telecharger_modele(
            lambda part: suivi("téléchargement du module vocal, une seule fois", part=part))
    suivi("préparation du son", part=0)
    debut = time.monotonic()
    return vocal.transcrire(media, lambda part, phrase: suivi(
        "transcription" + temps_restant(time.monotonic() - debut, part), part=part, phrase=phrase))


# --- X et LinkedIn : sous-titres de la publication, sinon transcription ------------

def decrire_publication(source, infos):
    """Titre, auteur et date d'une publication, d'après ce que renvoie yt-dlp."""
    if source.genre == "linkedin":
        titre, _, auteur = infos["title"].rpartition(" | ")
        if not titre:
            titre, auteur = infos["title"], ""
        # Le numéro d'une publication LinkedIn contient son heure exacte, en millisecondes.
        moment = (int(source.cle.split(":")[1]) >> 22) / 1000
        date = datetime.datetime.fromtimestamp(moment, datetime.UTC).date().isoformat()
        chaine = infos.get("uploader") or auteur
    else:
        # Le titre donné par yt-dlp est coupé : le texte complet est dans la description.
        titre = re.sub(r"\s*https://t\.co/\w+", "", infos.get("description") or "").strip() or infos["title"]
        rang = source.cle.partition("/")[2]
        titre += f" (vidéo {rang})" if rang else ""
        chaine, date = infos.get("uploader"), _date(infos)
    titre = " ".join(titre.split())
    if len(titre) > coeur.LONGUEUR_MAX_TITRE:
        titre = titre[:coeur.LONGUEUR_MAX_TITRE].rsplit(" ", 1)[0] + "…"
    return titre, chaine or "inconnue", date


def choisir_video(source, infos):
    """La vidéo demandée dans une publication, qui peut en contenir plusieurs."""
    videos = list(infos["entries"]) if "entries" in infos else [infos]
    rang = int(source.cle.partition("/")[2] or 0)
    if not videos:
        raise Echec(SANS_VIDEO)
    if len(videos) > 1 and not rang:
        raise PlusieursVideos([coeur.lire_source(f"{source.lien}/video/{n}")
                               for n in range(1, len(videos) + 1)])
    return videos[min(rang or 1, len(videos)) - 1]


def _choisir_sous_titres(dossier):
    """Le fichier de sous-titres à prendre : français, puis anglais, puis ce qu'il y a."""
    fichiers = sorted(dossier.glob("*.vtt"))
    codes = {f: f.stem.rsplit(".", 1)[-1] for f in fichiers}
    for voulue in ("fr", "en"):
        for fichier, code in codes.items():
            if _base(code) == voulue:
                return fichier, code
    return (fichiers[0], codes[fichiers[0]]) if fichiers else (None, None)


def _publication(source, suivi):
    suivi("lecture de la publication")
    with tempfile.TemporaryDirectory(prefix="transcripts-", ignore_cleanup_errors=True) as temporaire:
        temporaire = Path(temporaire)

        def telechargement(etat):
            total = etat.get("total_bytes") or etat.get("total_bytes_estimate")
            if etat["status"] == "downloading" and total and not etat["filename"].endswith(".vtt"):
                suivi("récupération du son", part=min(etat.get("downloaded_bytes", 0) / total, 1))

        options = _options(
            _JournalYtDlp(),
            outtmpl=str(temporaire / "media.%(ext)s"),
            # Le son seul quand il existe (X), sinon la plus petite vidéo (LinkedIn).
            format="bestaudio[tbr<=70]/worstaudio/worst",
            writesubtitles=True, subtitleslangs=["all"], subtitlesformat="vtt",
            fixup="never", progress_hooks=[telechargement])
        with yt_dlp.YoutubeDL(options) as ydl:
            infos = choisir_video(source, ydl.extract_info(source.lien, download=False))
            titre, chaine, date = decrire_publication(source, infos)
            suivi("recherche des sous-titres", titre=titre)

            ydl.params["skip_download"] = True
            if infos.get("requested_subtitles"):
                ydl.process_info(infos)
            fichier, langue = _choisir_sous_titres(temporaire)
            morceaux = coeur.lire_vtt(fichier.read_text(encoding="utf-8")) if fichier else []
            if morceaux:
                if source.genre == "linkedin":
                    # yt-dlp écrit toujours « en » pour LinkedIn, sans le savoir.
                    langue = coeur.deviner_langue(morceaux)
                origine = "sous-titres de la publication"
            else:
                suivi("récupération du son", part=0)
                ydl.params["skip_download"] = False
                ydl.process_info(infos)
                medias = [f for f in temporaire.iterdir() if f.suffix != ".vtt"]
                if not medias:
                    raise Echec(ILLISIBLE)
                langue, morceaux = _ecouter(medias[0], suivi)
                origine = "automatique, transcrit sur ce PC"
    return coeur.Video(source, titre, chaine, date, langue, origine), morceaux


# --- Fichiers du PC --------------------------------------------------------------

def _fichier(source, suivi):
    chemin = Path(source.lien)
    if not chemin.is_file():
        raise Echec("fichier introuvable : il a été déplacé ou supprimé.")
    langue, morceaux = _ecouter(chemin, suivi)
    video = coeur.Video(source, titre=chemin.stem, chaine=coeur.NOMS_DES_GENRES["fichier"],
                        date=vocal.informations(chemin), langue=langue,
                        origine="automatique, transcrit sur ce PC")
    return video, morceaux


# --- Entrée principale --------------------------------------------------------------

RECETTES = {"youtube": _youtube, "x": _publication, "linkedin": _publication, "fichier": _fichier}


def _chemin_libre(dossier, video):
    """Évite de confondre deux vidéos de même date, même chaîne et même titre."""
    suffixes = itertools.chain(["", f" [{coeur.nettoyer(video.source.numero)[:30]}]"],
                               (f" [{n}]" for n in itertools.count(2)))
    chemins = (dossier / coeur.nom_fichier(video, suffixe) for suffixe in suffixes)
    return next(chemin for chemin in chemins if not chemin.exists())


def recuperer(source, dossier, remplacer=None, suivi=lambda etape, **details: None):
    """Enregistre le transcript d'une vidéo et renvoie le chemin du fichier.

    `remplacer` : fichier existant à réécrire, seulement si l'utilisateur l'a accepté.
    `suivi` reçoit l'étape en cours, et peut lever une exception pour tout arrêter.
    Tout échec sort en `Echec`, avec une explication en français.
    """
    for essai in range(1, ESSAIS + 1):
        try:
            video, morceaux = RECETTES[source.genre](source, suivi)
            texte = coeur.composer(video, morceaux)
            if not texte:
                raise Echec(SANS_PAROLE)
            chemin = remplacer or _chemin_libre(Path(dossier), video)
            coeur.ecrire(chemin, texte, remplacer=bool(remplacer))
            return chemin
        except (PlusieursVideos, Arret):
            raise
        except Exception as erreur:
            if arret := next((e for e in _causes(erreur) if isinstance(e, Arret)), None):
                raise arret from None  # yt-dlp emballe les exceptions de `suivi` dans les siennes
            incomplete = _page_incomplete(erreur)
            if (incomplete or _est_reseau(erreur)) and essai < ESSAIS:
                raison = "page incomplète" if incomplete else "connexion difficile"
                suivi(f"{raison}, essai {essai + 1} sur {ESSAIS}")
                time.sleep(PAUSE_ENTRE_ESSAIS)
                continue
            echec = expliquer(erreur)
            if isinstance(echec, Bloque) and source.genre != "youtube":
                # Seul YouTube a une reprise automatique : ailleurs, l'utilisateur décide.
                echec = Echec(f"{coeur.NOMS_DES_GENRES[source.genre]} limite les demandes venant "
                              "de ta connexion. Réessaie plus tard.")
            raise echec from erreur
