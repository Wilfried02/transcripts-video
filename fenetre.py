"""La fenêtre du programme. L'affichage est dans le dossier `interface`."""

import ctypes
import json
import os
import sys
import tempfile
import threading
import time
import traceback
import webbrowser
from pathlib import Path

import coeur
from atelier import Atelier

INTERFACE = coeur.RESSOURCES / "interface"
DOSSIER = (coeur.PROGRAMME if coeur.EXECUTABLE else coeur.PROGRAMME.parents[1]) / "transcripts"
MEMOIRE = coeur.PROGRAMME / "en-attente.json"
REGLAGES = coeur.PROGRAMME / "reglages.json"
LOGO = INTERFACE / "logo.ico"
TITRE = "Transcripts vidéo"


def dossier_choisi():
    """Le dossier choisi par l'utilisateur, sinon « transcripts »."""
    try:
        return Path(json.loads(REGLAGES.read_text(encoding="utf-8"))["dossier"])
    except (OSError, ValueError, KeyError, TypeError):
        DOSSIER.mkdir(parents=True, exist_ok=True)
        return DOSSIER


class Pont:
    """Ce que l'interface peut demander au programme (les noms en `_` lui sont cachés)."""

    def __init__(self, atelier):
        self._atelier = atelier
        self._fenetre = None
        self._exploration = None  # change à chaque nouvelle liste : l'ancienne s'arrête
        self._trouvees = {}  # vidéos de la dernière liste montrée

    def etat(self, version_connue):
        if self._fenetre:
            # Windows ne demande confirmation à la fermeture que si une transcription serait perdue.
            self._fenetre.confirm_close = self._atelier.en_transcription()
        return self._atelier.etat(version_connue)

    def analyser(self, texte):
        """Ce que contient la zone de saisie, avant de lancer quoi que ce soit."""
        sources, pages, refus = coeur.lire_saisie(texte)
        compte = {}
        for lien in sources + pages:
            compte[lien.genre] = compte.get(lien.genre, 0) + 1
        return {"compte": compte, "videos": len(sources), "pages": len(pages), "refus": refus}

    def ajouter(self, texte):
        """Met les vidéos reconnues en file. Renvoie les liens refusés et les pages à explorer."""
        sources, pages, refus = coeur.lire_saisie(texte)
        if sources:
            self._atelier.ajouter(sources)
        return {"refus": refus, "pages": [p.lien for p in pages]}

    # --- Chaînes, playlists et pages web -------------------------------------------------

    def explorer(self, liens):
        """Liste les vidéos de ces pages, sans rien récupérer. None si la demande est annulée."""
        import exploration
        import recuperation

        jeton = self._exploration = object()
        dernier = [0.0, 0]  # moment du dernier affichage, vidéos des pages déjà lues

        def suivi(nombre):
            if self._exploration is not jeton:
                raise recuperation.Arret
            if self._fenetre and time.monotonic() - dernier[0] > 0.4:
                dernier[0] = time.monotonic()
                self._fenetre.evaluate_js(f"montrerRecherche({dernier[1] + nombre})")

        trouvees, reponse = {}, []
        for lien in liens:
            try:
                titre, groupes = exploration.lister(coeur.lire_lien(lien), suivi)
            except recuperation.Arret:
                return None
            except Exception as erreur:
                reponse.append({"titre": lien, "erreur": str(recuperation.expliquer(erreur)), "groupes": []})
                continue
            deja = {t["cle"] for t in self._atelier.bibliotheque()}
            en_file = self._atelier.en_file()
            page = {"titre": titre, "erreur": "", "groupes": []}
            for groupe in groupes:
                nouvelles = [v for v in groupe.videos if v.source.cle not in trouvees]
                trouvees.update({v.source.cle: v for v in nouvelles})
                page["groupes"].append({"titre": groupe.titre, "videos": [
                    {"cle": v.source.cle, "titre": v.titre or v.source.lien, "duree": v.duree,
                     "empeche": "déjà enregistrée" if v.source.cle in deja
                     else "déjà en attente" if v.source.cle in en_file else v.empeche}
                    for v in nouvelles]})
            reponse.append(page)
            dernier[1] = len(trouvees)
        if self._exploration is not jeton:
            return None
        self._trouvees = trouvees
        return reponse

    def annuler_exploration(self):
        self._exploration = None

    def ajouter_trouvees(self, cles):
        """Met en file les vidéos choisies dans la dernière liste montrée."""
        choisies = [self._trouvees[cle] for cle in cles if cle in self._trouvees]
        self._atelier.ajouter([v.source for v in choisies], {v.source.cle: v.titre for v in choisies})
        return len(choisies)

    def choisir_fichiers(self):
        import webview

        motifs = ";".join(f"*{e}" for e in sorted(coeur.EXTENSIONS))
        choix = self._fenetre.create_file_dialog(
            webview.FileDialog.OPEN, allow_multiple=True,
            file_types=(f"Vidéos et sons ({motifs})", "Tous les fichiers (*.*)"))
        return self._ajouter_fichiers(choix or [])

    def _ajouter_fichiers(self, chemins):
        sources, refus = [], []
        for chemin in chemins:
            try:
                sources.append(coeur.lire_fichier(chemin))
            except coeur.LienInvalide as erreur:
                refus.append((Path(chemin).name, str(erreur)))
        self._atelier.ajouter(sources)
        return refus

    def _fichiers_deposes(self, evenement):
        fichiers = (evenement.get("dataTransfer") or {}).get("files") or []
        chemins = [f["pywebviewFullPath"] for f in fichiers if f.get("pywebviewFullPath")]
        refus = self._ajouter_fichiers(chemins)
        self._fenetre.evaluate_js(f"montrerRefus({json.dumps(refus)})")

    def choisir_dossier(self):
        """Change le dossier des textes. Renvoie un message en cas d'échec."""
        import webview

        actuel = self._atelier.dossier
        choix = self._fenetre.create_file_dialog(
            webview.FileDialog.FOLDER, directory=str(actuel if actuel.is_dir() else DOSSIER))
        return self._changer_dossier(choix[0]) if choix else ""

    def _changer_dossier(self, dossier):
        try:
            with tempfile.TemporaryFile(dir=dossier):
                pass  # vérifie qu'on a le droit d'y écrire
            coeur.ecrire(REGLAGES, json.dumps({"dossier": str(dossier)}, ensure_ascii=False), remplacer=True)
        except OSError:
            return "Impossible d'écrire dans ce dossier. Choisis-en un autre."
        self._atelier.changer_dossier(dossier)
        return ""

    def retirer_attente(self, cles):
        self._atelier.retirer_attente(cles)

    def passer_devant(self, cles):
        self._atelier.passer_devant(cles)

    def relancer(self, cle):
        self._atelier.relancer([cle])

    def relancer_echecs(self):
        self._atelier.relancer_echecs()

    def retirer(self, cle):
        self._atelier.retirer(cle)

    def retirer_tout(self, etat):
        self._atelier.retirer_tout(etat)

    def reprendre_youtube(self):
        self._atelier.reprendre_youtube()

    # --- Transcripts enregistrés -------------------------------------------------------

    def _fiche(self, fichier):
        """Seuls les fichiers listés sont accessibles : jamais un chemin venu d'ailleurs."""
        return next((t for t in self._atelier.bibliotheque() if t["fichier"] == fichier), None)

    def lire(self, fichier):
        if not self._fiche(fichier):
            return None
        return (self._atelier.dossier / fichier).read_text(encoding="utf-8-sig", errors="replace")

    def ouvrir_fichier(self, fichier):
        if self._fiche(fichier):
            os.startfile(self._atelier.dossier / fichier)

    def ouvrir_dossier(self):
        if self._atelier.dossier.is_dir():
            os.startfile(self._atelier.dossier)

    def voir_video(self, fichier, secondes):
        """Ouvre la vidéo d'origine, au bon moment quand le site le permet."""
        fiche = self._fiche(fichier)
        try:
            source = coeur.lire_source(fiche["lien"])
        except (TypeError, coeur.LienInvalide) as erreur:
            return f"Impossible d'ouvrir la vidéo : {erreur}."
        if source.genre == "fichier":
            os.startfile(source.lien)
        else:
            moment = f"&t={int(secondes)}s" if source.genre == "youtube" and secondes else ""
            webbrowser.open(source.lien + moment)
        return None


def _autoriser_menu_coller(fenetre):
    """Rend le menu du clic droit (Copier, Coller), que pywebview désactive."""
    try:
        from System import Action

        def activer():
            fenetre.native.webview.CoreWebView2.Settings.AreDefaultContextMenusEnabled = True

        fenetre.native.Invoke(Action(activer))
    except Exception:
        pass  # confort seulement : Ctrl+C et Ctrl+V marchent toujours


def _habiller(fenetre):
    """Barre de titre blanche, comme la page (Windows 11 ; sans effet ailleurs)."""
    try:
        for attribut, couleur in ((35, 0xFFFFFF), (36, 0x1E2115)):  # fond, texte ; ordre bleu-vert-rouge
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(fenetre.native.Handle.ToInt64()), attribut,
                ctypes.byref(ctypes.c_int(couleur)), 4)
    except Exception:
        pass


class _Alimentation(ctypes.Structure):
    _fields_ = [("secteur", ctypes.c_ubyte), ("batterie", ctypes.c_ubyte), ("charge", ctypes.c_ubyte),
                ("economie", ctypes.c_ubyte), ("reste", ctypes.c_ulong), ("total", ctypes.c_ulong)]


def _sur_secteur():
    etat = _Alimentation()
    return bool(ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(etat))) and etat.secteur == 1


def _garder_eveille(atelier):
    """Empêche la veille automatique tant qu'il reste du travail et que le PC est branché.

    L'écran peut s'éteindre. Fermer le capot ou choisir « Mettre en veille » marche toujours.
    """
    while True:
        travail = atelier.occupe() and _sur_secteur()
        # ES_CONTINUOUS, avec ES_SYSTEM_REQUIRED pendant le travail ; Windows l'oublie à la fermeture.
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if travail else 0x80000000)
        time.sleep(20)


def _deja_ouverte():
    """Une seule fenêtre à la fois : si elle existe, on la ramène devant."""
    noyau, bureau = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("user32")
    _deja_ouverte.jeton = noyau.CreateMutexW(None, False, "transcripts-video-fenetre-unique")
    if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
        return False
    bureau.FindWindowW.restype = ctypes.c_void_p
    fenetre = ctypes.c_void_p(bureau.FindWindowW(None, TITRE))
    bureau.ShowWindow(fenetre, 9)  # SW_RESTORE
    bureau.SetForegroundWindow(fenetre)
    return True


def principal():
    import webview
    from webview.dom import DOMEventHandler

    # Sans identité propre, la barre des tâches montrerait le logo de Python.
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("transcripts.video")
    atelier = Atelier(dossier_choisi(), MEMOIRE)
    pont = Pont(atelier)
    fenetre = webview.create_window(
        TITRE, url=(INTERFACE / "index.html").as_uri(), js_api=pont,
        width=1180, height=780, min_size=(860, 560), background_color="#FFFFFF", text_select=True)
    pont._fenetre = fenetre

    def chargee():
        _autoriser_menu_coller(fenetre)
        fenetre.dom.document.events.drop += DOMEventHandler(pont._fichiers_deposes, prevent_default=True)

    fenetre.events.shown += lambda: _habiller(fenetre)
    fenetre.events.loaded += chargee
    atelier.demarrer()
    threading.Thread(target=_garder_eveille, args=(atelier,), daemon=True).start()
    webview.start(icon=str(LOGO), localization={
        "global.quitConfirmation": "Une transcription est en cours. Si tu fermes, elle "
                                   "recommencera à zéro à la prochaine ouverture."})
    atelier.fermer()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--processeur"]:  # l'exécutable se relance lui-même pour transcrire
        import vocal

        vocal.avec_le_processeur(sys.argv[2])
    elif not _deja_ouverte():
        try:
            principal()
            # Une page encore en cours de lecture garderait le programme ouvert, sans fenêtre.
            os._exit(0)
        except Exception:
            # Sans console, une erreur au démarrage serait invisible.
            ctypes.windll.user32.MessageBoxW(
                None, "Le programme n'a pas pu démarrer :\n\n" + traceback.format_exc()[-1200:], TITRE, 0x10)
            sys.exit(1)
