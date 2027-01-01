"""La file d'attente : ajoute, traite, met en pause et reprend les vidéos en arrière-plan."""

import json
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import coeur
import vocal

PAUSE_ENTRE_VIDEOS = 5  # secondes entre deux vidéos YouTube, pour ne pas être bloqué
# La même pour une longue liste, ou dès que YouTube a bloqué. Mesuré le 2026-12-30 sur une chaîne :
# avec 15 s, blocage à la 9e vidéo ; avec 45 s, 17 vidéos de suite sans blocage.
PAUSE_LENTE = 45
LONGUE_LISTE = 5
# Quand YouTube bloque (minutes) : 30 si la dernière reprise a donné au moins un texte, sinon 60.
# Mesuré du 30 décembre 2026 au 1er janvier 2027 : après environ 30 minutes d'attente, de 1 à 34
# vidéos ; après 2, 4 et 15 heures, 3, 2 et 1. Attendre plus d'une heure ne sert donc à rien.
ATTENTES_BLOCAGE = (30, 60)
RECUL_APRES_BLOCAGE = 10  # places perdues par une vidéo refusée deux fois de suite

# Deux files indépendantes : une longue transcription ne retarde pas YouTube, et inversement.
FILES = {"youtube": ("youtube",), "autres": ("x", "linkedin", "fichier")}


@dataclass
class Tache:
    source: coeur.Source
    etat: str = "attente"  # attente, cours, echec, existe
    titre: str = ""
    message: str = ""
    part: float | None = None  # avancement, de 0 à 1
    phrase: str = ""  # dernière phrase entendue pendant une transcription
    remplacer: str | None = None  # nom du fichier à réécrire, avec l'accord de l'utilisateur
    arretee: bool = False


class Atelier:
    def __init__(self, dossier, memoire, recuperer=None):
        self.dossier = Path(dossier)
        self.memoire = Path(memoire)  # vidéos pas encore terminées, gardées d'une fois sur l'autre
        self._recuperer = recuperer
        self._verrou = threading.Condition(threading.RLock())
        self._taches = {}
        self._version = 0
        self._ferme = False
        self._nouveaux = []  # noms des fichiers enregistrés depuis l'ouverture
        self._pause = {"jusqu_a": 0, "rang": 0, "recues": 0}  # blocage YouTube
        self._cache = {}
        self._fils = []
        self._charger()
        self._ralenti = self._pause["jusqu_a"] > 0  # rythme lent, gardé jusqu'à la fin de la liste

    # --- Démarrage, arrêt et mémoire -----------------------------------------------

    def demarrer(self):
        for file in FILES:
            fil = threading.Thread(target=self._boucle, args=(file,), daemon=True)
            fil.start()
            self._fils.append(fil)

    def fermer(self):
        with self._verrou:
            self._ferme = True
            self._verrou.notify_all()
        vocal.arreter()
        if self._fils:
            self._fils[-1].join(3)  # le temps d'effacer le son téléchargé

    def _reculer(self, cle):
        """Fait passer quelques vidéos devant celle-ci (verrou tenu)."""
        cles = list(self._taches)
        if cle in cles:
            rang = cles.index(cle)
            cles.insert(rang + RECUL_APRES_BLOCAGE, cles.pop(rang))
            self._taches = {c: self._taches[c] for c in cles}

    def occupe(self):
        """Vrai s'il reste des vidéos à traiter, même pendant une pause de YouTube."""
        with self._verrou:
            return any(t.etat in ("attente", "cours") for t in self._taches.values())

    def en_transcription(self):
        with self._verrou:
            return any(t.etat == "cours" and t.source.genre != "youtube" for t in self._taches.values())

    def _charger(self):
        try:
            donnees = json.loads(self.memoire.read_text(encoding="utf-8"))
            for t in donnees["taches"]:
                source = coeur.Source(**t.pop("source"))
                self._taches[source.cle] = Tache(source=source, **t)
            self._pause.update(donnees["pause"])
            self._pause["jusqu_a"] = min(self._pause["jusqu_a"], time.time() + ATTENTES_BLOCAGE[-1] * 60)
        except (OSError, ValueError, KeyError, TypeError):
            pass  # première ouverture, ou mémoire abîmée : on repart de zéro

    def _change(self, enregistrer=True):
        """À appeler, verrou tenu, après chaque changement."""
        self._version += 1
        self._verrou.notify_all()
        if enregistrer:
            taches = [{"source": asdict(t.source), "titre": t.titre, "remplacer": t.remplacer,
                       "etat": "attente" if t.etat == "cours" else t.etat, "message": t.message}
                      for t in self._taches.values()]
            texte = json.dumps({"taches": taches, "pause": self._pause}, ensure_ascii=False, indent=1)
            try:
                coeur.ecrire(self.memoire, texte, remplacer=True)
            except OSError:
                pass  # la mémoire est un confort : son absence n'arrête pas le travail

    # --- Actions de l'utilisateur -----------------------------------------------------

    def ajouter(self, sources, titres=None):
        """Met les vidéos en file. Celles qui ont déjà un fichier attendent une décision."""
        deja = {t["cle"]: t for t in self.bibliotheque()}
        titres = titres or {}
        with self._verrou:
            for source in sources:
                actuelle = self._taches.get(source.cle)
                if actuelle and actuelle.etat in ("attente", "cours"):
                    continue
                fichier = deja.get(source.cle)
                self._taches[source.cle] = (
                    Tache(source, etat="existe", titre=fichier["titre"], remplacer=fichier["fichier"])
                    if fichier else Tache(source, titre=titres.get(source.cle)
                                          or (actuelle.titre if actuelle else "")))
            self._change()

    def en_file(self):
        """Clés des vidéos déjà demandées, qui attendent leur tour ou sont en cours."""
        with self._verrou:
            return {cle for cle, t in self._taches.items() if t.etat in ("attente", "cours")}

    def relancer(self, cles):
        """Réessaie ces vidéos (ou accepte le remplacement de leur fichier)."""
        with self._verrou:
            for cle in cles:
                tache = self._taches.get(cle)
                if tache and tache.etat in ("echec", "existe"):
                    tache.etat, tache.message, tache.part = "attente", "", None
            self._change()

    def relancer_echecs(self):
        with self._verrou:
            self.relancer([c for c, t in self._taches.items() if t.etat == "echec"])

    def retirer(self, cle):
        with self._verrou:
            tache = self._taches.get(cle)
            if tache and tache.etat == "cours":
                tache.arretee, tache.message = True, "arrêt en cours"
                if tache.source.genre != "youtube":
                    vocal.arreter()
            elif tache:
                del self._taches[cle]
            self._change()

    def retirer_tout(self, etat):
        """Vide d'un coup les vidéos en attente, ou celles en échec."""
        with self._verrou:
            self._taches = {c: t for c, t in self._taches.items() if t.etat != etat}
            self._change()

    def retirer_attente(self, cles):
        """Retire ces vidéos, si elles attendent encore."""
        cles = set(cles)
        with self._verrou:
            self._taches = {c: t for c, t in self._taches.items() if c not in cles or t.etat != "attente"}
            self._change()

    def passer_devant(self, cles):
        """Ces vidéos seront traitées avant les autres, dans l'ordre donné."""
        with self._verrou:
            devant = {c: self._taches[c] for c in cles if c in self._taches}
            self._taches = {**devant, **{c: t for c, t in self._taches.items() if c not in devant}}
            self._change()

    def changer_dossier(self, dossier):
        """Tous les textes pas encore enregistrés iront dans ce dossier."""
        with self._verrou:
            self.dossier = Path(dossier)
            self._nouveaux = []
            a_revoir = []
            for tache in self._taches.values():
                if tache.remplacer and tache.etat != "cours":
                    tache.remplacer = None  # ce fichier est resté dans l'ancien dossier
                    if tache.etat == "existe":
                        a_revoir.append(tache.source)
            self.ajouter(a_revoir)

    def reprendre_youtube(self):
        """Fin de l'attente décidée par l'utilisateur."""
        with self._verrou:
            self._pause["jusqu_a"] = 0
            self._change()

    # --- État montré par la fenêtre -----------------------------------------------------

    def etat(self, version_connue=-1):
        """Tout ce que la fenêtre affiche, ou None si rien n'a changé."""
        bibliotheque = self.bibliotheque()
        absent = not self.dossier.is_dir()
        with self._verrou:
            signature = [self._version, absent, len(bibliotheque), max((t["ordre"] for t in bibliotheque), default=0)]
            if signature == version_connue:
                return None
            attente = self._pause["jusqu_a"] > time.time()
            return {
                "version": signature,
                "taches": [{"cle": cle, "genre": t.source.genre, "lien": t.source.lien, "etat": t.etat,
                            "titre": t.titre, "message": t.message, "part": t.part, "phrase": t.phrase}
                           for cle, t in self._taches.items()],
                "bibliotheque": [{**t, "nouveau": t["fichier"] in self._nouveaux} for t in bibliotheque],
                "pause_youtube": self._pause["jusqu_a"] if attente else None,
                "dossier": str(self.dossier),
                "dossier_absent": absent,
            }

    def bibliotheque(self):
        """Les transcripts du dossier, le plus récemment enregistré en premier."""
        cache, resultat = {}, []
        for chemin in self.dossier.glob("*.txt"):
            try:
                infos = chemin.stat()
                repere = (chemin.name, infos.st_mtime_ns, infos.st_size)
                fiche = self._cache.get(repere) or self._fiche(chemin, infos.st_mtime)
            except OSError:
                continue
            cache[repere] = fiche
            if fiche["titre"]:
                resultat.append(fiche)
        self._cache = cache
        return sorted(resultat, key=lambda t: t["ordre"], reverse=True)

    @staticmethod
    def _fiche(chemin, ordre):
        champs = coeur.lire_entete(chemin)
        cle = coeur.cle_du_lien(champs.get("Lien", ""))
        return {"fichier": chemin.name, "cle": cle, "genre": cle.split(":")[0] if cle else "",
                "titre": champs.get("Titre", ""), "chaine": champs.get("Chaîne", ""),
                "date": champs.get("Date de la vidéo", ""), "langue": champs.get("Langue", ""),
                "lien": champs.get("Lien", ""), "ordre": ordre}

    # --- Travail en arrière-plan ----------------------------------------------------------

    def _prochaine(self, file):
        """Attend puis renvoie la prochaine vidéo de cette file ; None à la fermeture."""
        with self._verrou:
            while not self._ferme:
                delai = None
                tache = next((t for t in self._taches.values()
                              if t.etat == "attente" and t.source.genre in FILES[file]), None)
                if tache and file == "youtube":
                    delai = self._pause["jusqu_a"] - time.time()
                if tache and not self.dossier.is_dir():
                    delai = 5  # disque débranché : attendre son retour plutôt que tout mettre en échec
                elif tache and (delai is None or delai <= 0):
                    tache.etat, tache.message, tache.part = "cours", "démarrage", None
                    self._change()
                    return tache
                # Par petites étapes : après une mise en veille du PC, l'heure a sauté.
                self._verrou.wait(None if delai is None else min(delai, 20))
        return None

    def _boucle(self, file):
        while tache := self._prochaine(file):
            self._traiter(tache)
            if file == "youtube":
                time.sleep(self._pause_suivante())

    def _pause_suivante(self):
        with self._verrou:
            if self._pause["jusqu_a"] > time.time():
                return 0  # YouTube vient de bloquer : l'attente est déjà fixée, et bien plus longue
            restantes = sum(t.etat == "attente" and t.source.genre == "youtube" for t in self._taches.values())
            self._ralenti = restantes > LONGUE_LISTE or (self._ralenti and restantes > 0)
            return PAUSE_LENTE if self._ralenti else PAUSE_ENTRE_VIDEOS

    def _noter_erreur(self, cle, erreur):
        """Détail technique, pour comprendre plus tard une panne que la phrase affichée résume."""
        cause = erreur.__cause__ or erreur
        ligne = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {cle} {type(cause).__name__}: {cause}"
        try:
            with open(self.memoire.with_name("erreurs.log"), "a", encoding="utf-8") as journal:
                journal.write(" ".join(ligne.split())[:600] + "\n")
        except OSError:
            pass

    def _traiter(self, tache):
        import recuperation  # chargé ici : la fenêtre s'ouvre ainsi tout de suite

        def suivi(etape, titre=None, part=None, phrase=""):
            with self._verrou:
                if tache.arretee or self._ferme:
                    raise recuperation.Arret
                tache.message, tache.part, tache.phrase = etape, part, phrase
                tache.titre = titre or tache.titre
                self._change(enregistrer=bool(titre))

        cle = tache.source.cle
        try:
            chemin = (self._recuperer or recuperation.recuperer)(
                tache.source, self.dossier,
                self.dossier / tache.remplacer if tache.remplacer else None, suivi)
        except recuperation.Arret:
            with self._verrou:
                if not self._ferme:
                    self._taches.pop(cle, None)
                    self._change()
        except recuperation.PlusieursVideos as erreur:
            with self._verrou:
                self._taches.pop(cle, None)
                self.ajouter(erreur.sources)
        except recuperation.Bloque as erreur:
            with self._verrou:
                self._noter_erreur(cle, erreur)
                # La vidéo n'est pas en échec : elle repassera, avec toutes celles qui attendent.
                rang = 0 if self._pause["recues"] else self._pause["rang"]
                rang = min(rang, len(ATTENTES_BLOCAGE) - 1)
                self._pause = {"jusqu_a": time.time() + ATTENTES_BLOCAGE[rang] * 60, "rang": rang + 1,
                               "recues": 0}
                self._ralenti = True
                tache.etat, tache.message, tache.part = "attente", "", None
                if rang:
                    self._reculer(cle)  # si c'est elle qui pose problème, qu'elle n'arrête pas les autres
                if tache.arretee:
                    self._taches.pop(cle, None)
                self._change()
        except Exception as erreur:
            with self._verrou:
                self._noter_erreur(cle, erreur)
                tache.etat, tache.part, tache.phrase = "echec", None, ""
                tache.message = str(recuperation.expliquer(erreur))
                self._change()
        else:
            with self._verrou:
                self._nouveaux.append(chemin.name)
                self._taches.pop(cle, None)
                if tache.source.genre == "youtube":
                    self._pause["jusqu_a"] = 0
                    self._pause["recues"] += 1
                self._change()
