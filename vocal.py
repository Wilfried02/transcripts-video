"""Transcription du son sur ce PC, avec le modèle Whisper. Rien n'est envoyé sur internet.

Le calcul se fait dans un programme séparé : la fenêtre reste fluide, et une transcription
peut être arrêtée à tout moment. Deux moteurs, avec le même modèle :
- la carte graphique NVIDIA (whisper-cli, dans `modeles/carte-graphique`), si elle est là ;
- sinon, ou si elle échoue, le processeur (ce même fichier, lancé avec un son).
"""

import hashlib
import json
import msvcrt
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import coeur
from coeur import Echec

MODELE = coeur.PROGRAMME / "modeles" / "ggml-large-v3-turbo-q5_0.bin"
# Version figée : le contenu reçu est comparé à cette empreinte avant d'être utilisé.
URL_MODELE = ("https://huggingface.co/ggerganov/whisper.cpp/resolve/"
              "5359861c739e955e79d9a303bcbc70fb988958b1/ggml-large-v3-turbo-q5_0.bin")
TAILLE_MODELE = 574041195
EMPREINTE_MODELE = "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2"

CARTE_GRAPHIQUE = MODELE.parent / "carte-graphique" / "whisper-cli.exe"

# L'exécutable apporte son propre ffmpeg ; sinon, c'est celui du PC qui sert.
os.environ["PATH"] = f"{coeur.PROGRAMME / 'ffmpeg'}{os.pathsep}{os.environ.get('PATH', '')}"

FREQUENCE = 16000  # échantillons par seconde attendus par Whisper
OCTETS_PAR_SECONDE = FREQUENCE * 2
FILS = max(2, (os.cpu_count() or 4) // 2)  # la moitié du processeur reste libre
PHRASE = re.compile(r"\[(\d+):(\d\d):(\d\d)\.(\d{3}) --> (\d+):(\d\d):(\d\d)\.(\d{3})\]\s*(.*)")
LANGUE = re.compile(r"auto-detected language: (\w+)")
_un_seul_telechargement = threading.Lock()
_processus = None  # transcription en cours, s'il y en a une


# --- Modèle --------------------------------------------------------------------

def modele_pret():
    return MODELE.exists() and MODELE.stat().st_size == TAILLE_MODELE


def telecharger_modele(progres=lambda part: None):
    """Télécharge le modèle ; après une coupure, reprend là où il s'était arrêté."""
    import requests

    MODELE.parent.mkdir(exist_ok=True)
    partiel = MODELE.with_suffix(".partiel")
    with _un_seul_telechargement, open(MODELE.with_suffix(".verrou"), "w") as verrou:
        try:
            # Deux programmes qui écrivent dans le même fichier l'abîmeraient.
            msvcrt.locking(verrou.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise Echec("le module vocal est déjà en cours de téléchargement dans une autre "
                        "fenêtre. Réessaie quand il sera terminé.") from None
        if modele_pret():
            return
        recu = partiel.stat().st_size if partiel.exists() else 0
        if recu < TAILLE_MODELE:
            entetes = {"Range": f"bytes={recu}-"} if recu else {}
            with requests.get(URL_MODELE, headers=entetes, stream=True, timeout=(60, 120)) as reponse:
                reponse.raise_for_status()
                if reponse.status_code != 206:
                    recu = 0  # le serveur renvoie tout depuis le début
                with open(partiel, "ab" if recu else "wb") as fichier:
                    for bloc in reponse.iter_content(256 * 1024):
                        fichier.write(bloc)
                        recu += len(bloc)
                        progres(recu / TAILLE_MODELE)
        with open(partiel, "rb") as fichier:
            empreinte = hashlib.file_digest(fichier, "sha256").hexdigest()
        if empreinte != EMPREINTE_MODELE:
            partiel.unlink()
            raise Echec("le modèle vocal reçu est abîmé. Réessaie : il sera téléchargé de nouveau.")
        os.replace(partiel, MODELE)


# --- Côté programme principal ------------------------------------------------------

def _sans_fenetre():
    """Pas de fenêtre noire, et priorité basse pour ne pas ralentir le PC."""
    return subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS


def informations(media):
    """Date de tournage inscrite dans le fichier (AAAA-MM-JJ), ou None."""
    sonde = shutil.which("ffprobe")
    if not sonde:
        return None
    resultat = subprocess.run(
        [sonde, "-v", "error", "-show_entries", "format_tags=creation_time", "-of", "json", str(media)],
        capture_output=True, stdin=subprocess.DEVNULL, creationflags=_sans_fenetre(), timeout=60)
    try:
        date = json.loads(resultat.stdout)["format"]["tags"]["creation_time"][:10]
    except (ValueError, KeyError):
        return None
    # Certains appareils écrivent 1904 ou 1970 quand ils ne connaissent pas la date.
    return date if date[:4].isdigit() and int(date[:4]) > 1990 else None


def arreter():
    """Arrête tout de suite la transcription en cours."""
    if _processus:
        _processus.kill()


def _extraire_son(media, destination):
    """Convertit le son de n'importe quel média au format attendu par Whisper."""
    if not shutil.which("ffmpeg"):
        raise Echec("il manque ffmpeg, qui lit le son des vidéos. Dans un terminal : "
                    "winget install Gyan.FFmpeg")
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(media), "-vn", "-ac", "1",
         "-ar", str(FREQUENCE), "-c:a", "pcm_s16le", str(destination)],
        stdin=subprocess.DEVNULL, capture_output=True, creationflags=_sans_fenetre())
    duree = destination.stat().st_size / OCTETS_PAR_SECONDE if destination.exists() else 0
    if duree < 0.5:
        raise Echec("aucun son lisible dans cette vidéo. Aucun fichier créé.")
    return duree


def _moteurs(son):
    """Les commandes à essayer, de la plus rapide à la plus sûre."""
    if CARTE_GRAPHIQUE.exists():
        # -mc 0 : chaque passage est écouté sans se fier au précédent, ce qui évite les répétitions.
        # Le modèle est donné par son seul nom : whisper-cli lit mal les chemins accentués.
        yield [str(CARTE_GRAPHIQUE), "-m", MODELE.name, "-f", str(son), "-l", "auto", "-mc", "0",
               "-t", str(FILS)]
    if coeur.EXECUTABLE:
        yield [sys.executable, "--processeur", str(son)]
    else:
        yield [sys.executable, str(Path(__file__).resolve()), str(son)]


def _secondes(h, m, s, ms):
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def _suivre(commande, duree, avance):
    """Lance un moteur et lit ses phrases au fur et à mesure ; None s'il échoue."""
    global _processus
    processus = _processus = subprocess.Popen(
        commande, cwd=MODELE.parent, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        encoding="utf-8", errors="replace", creationflags=_sans_fenetre(),
        env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    langue, phrases = None, []
    try:
        for ligne in processus.stdout:
            if trouve := PHRASE.match(ligne):
                debut, fin = _secondes(*trouve.groups()[:4]), _secondes(*trouve.groups()[4:8])
                texte = trouve[9].strip()
                # Sur un silence, Whisper écrit souvent un simple « . » ou « … ».
                if any(c.isalnum() for c in texte):
                    phrases.append((debut, texte))
                avance(min(fin / duree, 1), texte)
            elif trouve := LANGUE.search(ligne):
                langue = trouve[1]
        reussi = processus.wait() == 0
    finally:
        processus.kill()
        processus.wait()
        _processus = None
    return (langue, phrases) if reussi else None


def transcrire(media, avance=lambda part, phrase: None):
    """Renvoie (langue, [(début en secondes, texte)]).

    `avance` reçoit la part déjà faite (0 à 1) et la dernière phrase entendue ; si elle
    lève une exception, la transcription est arrêtée tout de suite.
    """
    with tempfile.TemporaryDirectory(prefix="transcripts-", ignore_cleanup_errors=True) as dossier:
        son = Path(dossier) / "son.wav"
        duree = _extraire_son(media, son)
        for commande in _moteurs(son):
            avance(0, "")  # lève aussi l'exception d'arrêt, si l'utilisateur vient d'arrêter
            if resultat := _suivre(commande, duree, avance):
                return resultat
        avance(0, "")
    raise Echec("la transcription s'est arrêtée avant la fin. Réessaie.")


# --- Moteur du processeur, lancé comme programme séparé -------------------------------

def _heure(centiemes):
    return f"{centiemes // 360000:02d}:{centiemes // 6000 % 60:02d}:{centiemes // 100 % 60:02d}.{centiemes % 100:02d}0"


def avec_le_processeur(son):
    """Écrit les phrases exactement comme whisper-cli."""
    if sys.stdout is None:  # exécutable sans console
        sys.stdout = open(1, "w", closefd=False)
    sys.stdout.reconfigure(encoding="utf-8")
    import _pywhispercpp
    from pywhispercpp.model import Model

    modele = Model(str(MODELE), redirect_whispercpp_logs_to=None, print_progress=False,
                   print_realtime=False, n_threads=FILS, language="auto", no_context=True)
    modele.transcribe(son, new_segment_callback=lambda s: print(
        f"[{_heure(s.t0)} --> {_heure(s.t1)}]  {' '.join(s.text.split())}", flush=True))
    print("auto-detected language:",
          _pywhispercpp.whisper_lang_str(_pywhispercpp.whisper_full_lang_id(modele._ctx)), flush=True)


if __name__ == "__main__":
    avec_le_processeur(sys.argv[1])
