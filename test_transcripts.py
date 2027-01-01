"""Tests sans internet. À lancer avec : .venv\\Scripts\\python.exe -m unittest"""

import re
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import requests
import youtube_transcript_api as yta
from yt_dlp.networking.exceptions import TransportError
from yt_dlp.utils import DownloadError, ExtractorError

import atelier
import coeur
import exploration
import fenetre
import recuperation
import vocal

ID = "n3XxEu-NBBI"
AUTRE = "Fr0nWZa59BQ"
LINKEDIN = "7151241570371948544"


def youtube(id_video=ID):
    return coeur.lire_source(f"https://youtu.be/{id_video}")


def video(**changements):
    base = dict(source=youtube(), titre="Un titre", chaine="Une chaîne", date="2026-04-17",
                langue="fr", origine="automatique")
    return coeur.Video(**{**base, **changements})


class AvecDossier(unittest.TestCase):
    def setUp(self):
        temporaire = tempfile.TemporaryDirectory()
        self.addCleanup(temporaire.cleanup)
        self.dossier = Path(temporaire.name)

    def noms(self):
        return sorted(c.name for c in self.dossier.iterdir())

    def remplacer(self, cible, **options):
        morceau = mock.patch(cible, **options)
        self.addCleanup(morceau.stop)
        return morceau.start()


class Liens(AvecDossier):
    def test_youtube(self):
        for lien in (
            f"https://www.youtube.com/watch?v={ID}",
            f"http://youtube.com/watch?v={ID}",
            f"https://m.youtube.com/watch?app=desktop&v={ID}&t=120s",
            f"https://www.youtube.com/watch?v={ID}&list=PL123&index=4",
            f"https://www.youtube.com/watch?v={ID}&pp=0gcJCfMIAYcqIYzv",
            f"www.youtube.com/watch?v={ID}",
            f"https://youtu.be/{ID}?si=abcDEF&t=30",
            f"https://youtube.com/shorts/{ID}?feature=share",
            f"https://www.youtube.com/live/{ID}?si=xyz",
            f"https://www.youtube.com/live/{ID}/",
            f"  <https://youtu.be/{ID}>, ",
            f"HTTPS://YOUTU.BE/{ID}",
        ):
            with self.subTest(lien=lien):
                self.assertEqual(coeur.lire_source(lien), coeur.Source(
                    "youtube", f"youtube:{ID}", f"https://www.youtube.com/watch?v={ID}"))

    def test_x(self):
        for lien, cle, complet in (
            ("https://x.com/abc_1/status/160000?s=20", "x:160000", "https://x.com/abc_1/status/160000"),
            ("https://twitter.com/abc/status/160000", "x:160000", "https://x.com/abc/status/160000"),
            ("https://mobile.twitter.com/abc/status/160000/video/2", "x:160000/2",
             "https://x.com/abc/status/160000/video/2"),
            ("x.com/i/web/status/160000", "x:160000", "https://x.com/i/status/160000"),
            ("https://x.com/i/broadcasts/1MKgNNXAZdmxL", "x:1MKgNNXAZdmxL",
             "https://x.com/i/broadcasts/1MKgNNXAZdmxL"),
        ):
            with self.subTest(lien=lien):
                self.assertEqual(coeur.lire_source(lien), coeur.Source("x", cle, complet))

    def test_linkedin(self):
        for lien in (
            f"https://www.linkedin.com/posts/a-b_un-titre-activity-{LINKEDIN}-4Gu7?utm_source=share&rcm=1",
            f"https://fr.linkedin.com/posts/a-b_un-titre-ugcPost-{LINKEDIN}-mM20/",
            f"https://www.linkedin.com/feed/update/urn:li:activity:{LINKEDIN}/",
            f"https://www.linkedin.com/feed/update/urn%3Ali%3Aactivity%3A{LINKEDIN}",
        ):
            with self.subTest(lien=lien):
                source = coeur.lire_source(lien)
                self.assertEqual((source.genre, source.cle), ("linkedin", f"linkedin:{LINKEDIN}"))
                self.assertNotIn("?", source.lien)

    def test_fichier_du_pc(self):
        media = self.dossier / "Mon Live, 12 déc.MP4"
        media.touch()
        for texte in (str(media), f'"{media}"'):
            source = coeur.lire_source(texte)
            self.assertEqual((source.genre, Path(source.lien).name), ("fichier", media.name))
        self.assertEqual(coeur.cle_du_lien(source.lien), source.cle)
        with self.assertRaisesRegex(coeur.LienInvalide, "introuvable"):
            coeur.lire_source(str(self.dossier / "absent.mp4"))
        with self.assertRaisesRegex(coeur.LienInvalide, "ni une vidéo"):
            coeur.lire_source(str(self.dossier / "notes.docx"))

    def test_refus(self):
        for lien, raison in (
            ("https://vimeo.com/123456", "mène à une page"),
            (f"https://faux-youtube.com/watch?v={ID}", "mène à une page"),
            (f"https://youtube.com.exemple.net/watch?v={ID}", "mène à une page"),
            ("https://www.youtube.com/@kadercalls", "mène à une page"),
            ("https://www.youtube.com/feed/trending", "pas celui d'une vidéo"),
            ("https://www.youtube.com/playlist?list=PL123", "playlist incomplet"),
            ("https://www.youtube.com/playlist?list=WL", "liste personnelle"),
            (f"https://www.youtube.com/playlist?list=RD{ID}", "mix automatique"),
            ("vimeo.com/123456", "pas un lien"),
            ("http://localhost/x", "pas un lien"),
            ("https://www.youtube.com/watch?v=court", "incomplet"),
            (f"https://youtu.be/{ID}x", "incomplet"),
            ("https://youtu.be/", "incomplet"),
            ("https://x.com/abc", "pas celui d'une publication"),
            ("https://www.linkedin.com/in/quelquun", "Copier le lien vers le post"),
            ("https://t.co/abc", "raccourci"),
            ("https://lnkd.in/abc", "raccourci"),
            ("http://[abc", "pas un lien"),
            ("bonjour", "pas un lien"),
        ):
            with self.subTest(lien=lien), self.assertRaisesRegex(coeur.LienInvalide, raison):
                coeur.lire_source(lien)

    def test_plusieurs_lignes(self):
        media = self.dossier / "un live.mp4"
        media.touch()
        texte = (f"https://youtu.be/{ID}\n\n  https://x.com/a/status/160000  \r\n"
                 f"https://www.youtube.com/watch?v={ID}\nune phrase quelconque\n{media}\n")
        sources, pages, refus = coeur.lire_saisie(texte)
        self.assertEqual(pages, [])
        self.assertEqual([s.genre for s in sources], ["youtube", "x", "fichier"])
        self.assertEqual([r[0] for r in refus], ["une phrase quelconque"])

    def test_liens_colles_et_titre_devant(self):
        colles = f"https://youtu.be/{ID}https://youtu.be/{AUTRE}"
        self.assertEqual(coeur.lire_saisie(colles), ([youtube(), youtube(AUTRE)], [], []))
        self.assertEqual(coeur.lire_saisie(f"Ma vidéo : https://youtu.be/{ID}"), ([youtube()], [], []))

    def test_pages(self):
        base = "https://www.youtube.com/"
        for lien, genre, attendu in (
            (base + "@MeteoraCameroun/videos", "chaine", base + "@MeteoraCameroun/videos"),
            ("youtube.com/@MeteoraCameroun?si=abc", "chaine", base + "@MeteoraCameroun"),
            (base + "@a/featured", "chaine", base + "@a"),
            ("https://m.youtube.com/channel/UCabc/shorts", "chaine", base + "channel/UCabc/shorts"),
            (base + "c/Nom", "chaine", base + "c/Nom"),
            (base + "playlist?list=PL1234567890&si=x", "playlist", base + "playlist?list=PL1234567890"),
            (base + "embed/videoseries?list=PL1234567890", "playlist", base + "playlist?list=PL1234567890"),
            ("https://exemple.fr/cours?page=2", "page", "https://exemple.fr/cours?page=2"),
        ):
            with self.subTest(lien=lien):
                page = coeur.lire_lien(lien)
                self.assertEqual((page.genre, page.lien), (genre, attendu))
        # Une vidéo ouverte depuis une playlist reste une seule vidéo.
        self.assertEqual(coeur.lire_lien(f"{base}watch?v={ID}&list=PL1234567890"), youtube())
        sources, pages, refus = coeur.lire_saisie(f"{base}@a\nhttps://youtu.be/{ID}\n{base}@a?x=1")
        self.assertEqual((sources, len(pages), refus), ([youtube()], 1, []))


class NomsDeFichier(unittest.TestCase):
    def test_nom_simple(self):
        self.assertEqual(coeur.nom_fichier(video()), "2026-04-17 - Une chaîne - Un titre.txt")

    def test_caracteres_interdits(self):
        nom = coeur.nom_fichier(video(titre='SOL/USDC : "100%" <gain> ? * a|b\\c\n\u200bfin...',
                                      chaine=" Nom: étrange. "))
        self.assertEqual(nom, "2026-04-17 - Nom étrange - SOL-USDC 100% gain a-b-c fin.txt")
        self.assertIsNone(re.search(r'[<>:"/\\|?*\x00-\x1f]', nom))

    def test_120_caracteres_au_plus(self):
        for suffixe in ("", f" [{ID}]"):
            nom = coeur.nom_fichier(video(titre="mot " * 100, chaine="c" * 100), suffixe)
            self.assertLessEqual(len(nom), 120)
            self.assertTrue(nom.endswith(f"{suffixe}.txt"))
            self.assertNotIn(" .txt", nom)

    def test_titre_vide_ou_date_absente(self):
        self.assertEqual(coeur.nom_fichier(video(titre="???", chaine="?", date=None)),
                         f"date inconnue - chaîne inconnue - {ID}.txt")


class Format(unittest.TestCase):
    def test_fichier_complet(self):
        morceaux = [(0.0, "bonjour à tous"), (4.2, "on parle\nde Meteora"), (31.9, "la suite"),
                    (61.0, "encore"), (62.5, "  "), (64.0, "[Musique]")]
        self.assertEqual(coeur.composer(video(), morceaux), (
            "Titre : Un titre\n"
            "Chaîne : Une chaîne\n"
            "Date de la vidéo : 2026-04-17\n"
            f"Lien : https://www.youtube.com/watch?v={ID}\n"
            "Langue : fr (automatique)\n"
            "\n"
            "[00:00] bonjour à tous on parle de Meteora\n"
            "[00:31] la suite encore\n"
            "[01:04] [Musique]\n"))

    def test_nouveau_paragraphe_apres_30_secondes(self):
        self.assertEqual(coeur.paragraphes([(5, "a"), (34.9, "b"), (35, "c")]),
                         ["[00:05] a b", "[00:35] c"])

    def test_minutage(self):
        self.assertEqual([coeur.minutage(s) for s in (0, 35.9, 60, 3599, 4530, 7205)],
                         ["[00:00]", "[00:35]", "[01:00]", "[59:59]", "[75:30]", "[120:05]"])

    def test_date_et_langue_inconnues(self):
        texte = coeur.composer(video(date=None, langue=None, origine="manuel"), [(0, "x")])
        self.assertIn("Langue : inconnue (manuel)\n", texte)
        self.assertIn("Date de la vidéo : inconnue\n", texte)

    def test_aucune_parole(self):
        self.assertEqual(coeur.composer(video(), [(0, " \n ")]), "")

    def test_sous_titres_vtt(self):
        vtt = ("WEBVTT\r\nX-TIMESTAMP-MAP=LOCAL:00:00:00.000\r\n\r\n1\r\n00:01.500 --> 00:03.000 align:start\r\n"
               "<v Bob>Salut &amp; merci</v>\r\nà tous\r\n\r\n01:02:03.000 --> 01:02:04.000\r\nfin\r\n\r\n"
               "00:00:09.000 --> 00:00:10.000\r\n\r\n")
        self.assertEqual(coeur.lire_vtt(vtt), [(1.5, "Salut & merci\nà tous"), (3723.0, "fin")])

    def test_deviner_la_langue(self):
        self.assertEqual(coeur.deviner_langue([(0, "vous allez voir que le prix est dans la fourchette")]), "fr")
        self.assertEqual(coeur.deviner_langue([(0, "this is the price that you want for the pool")]), "en")
        self.assertIsNone(coeur.deviner_langue([(0, "hola amigos, vamos a ver una piscina nueva")]))
        self.assertIsNone(coeur.deviner_langue([]))


class Ecriture(AvecDossier):
    def test_ne_remplace_pas_sans_accord(self):
        chemin = self.dossier / "a.txt"
        coeur.ecrire(chemin, "un\n")
        with self.assertRaises(FileExistsError):
            coeur.ecrire(chemin, "deux\n")
        self.assertEqual(chemin.read_bytes(), b"un\n")
        coeur.ecrire(chemin, "é\n", remplacer=True)
        self.assertEqual(chemin.read_bytes(), "é\n".encode("utf-8"))
        self.assertEqual(self.noms(), ["a.txt"])


def piste(code, automatique, textes=((0.0, "bonjour"),)):
    return SimpleNamespace(language_code=code, is_generated=automatique,
                           fetch=lambda: [SimpleNamespace(start=d, text=t) for d, t in textes])


class ChoixDesSousTitres(unittest.TestCase):
    def choisir(self, *pistes, origine=None):
        choix = recuperation.choisir_piste(pistes, origine)
        return choix.language_code, choix.is_generated

    def test_ordre(self):
        fr, fr_ca, en = piste("fr", False), piste("fr-CA", False), piste("en-GB", False)
        en_auto, es = piste("en", True), piste("es", False)
        self.assertEqual(self.choisir(en_auto, es, en, fr_ca, fr), ("fr", False))
        self.assertEqual(self.choisir(en_auto, es, en, fr_ca), ("fr-CA", False))
        self.assertEqual(self.choisir(en_auto, es, en), ("en-GB", False))
        self.assertEqual(self.choisir(es, en_auto), ("en", True))

    def test_doublages_automatiques(self):
        doublages = [piste(c, True) for c in ("ar", "fr-FR", "en", "de-DE")]
        self.assertEqual(self.choisir(*doublages, origine="en-US"), ("en", True))
        with self.assertRaisesRegex(coeur.Echec, "langue d'origine"):
            self.choisir(*doublages)

    def test_rien_d_utilisable(self):
        with self.assertRaisesRegex(coeur.Echec, "seulement : es"):
            self.choisir(piste("es", False))
        with self.assertRaisesRegex(coeur.Echec, "pas de sous-titres"):
            self.choisir()

    def test_langue_parlee(self):
        formats = [{"language": "fr-FR", "language_preference": -1},
                   {"language": "en-US", "language_preference": 10}, {"language": None}]
        self.assertEqual(recuperation.langue_parlee({"formats": formats}), "en-US")
        self.assertIsNone(recuperation.langue_parlee({}))


class Publications(unittest.TestCase):
    def test_linkedin(self):
        source = coeur.lire_source(f"https://www.linkedin.com/feed/update/urn:li:activity:{LINKEDIN}")
        # Date vérifiée sur la page réelle : publiée le 11 janvier 2024.
        self.assertEqual(recuperation.decrire_publication(source, {"title": "A | B | MathWorks"}),
                         ("A | B", "MathWorks", "2024-01-11"))
        self.assertEqual(recuperation.decrire_publication(source, {"title": "Sans auteur"})[:2],
                         ("Sans auteur", "inconnue"))

    def test_x(self):
        infos = {"title": "Kader - Coupé...", "description": "Texte complet\nde la publication https://t.co/abc",
                 "uploader": "Kader", "upload_date": "20260911"}
        source = coeur.lire_source("https://x.com/k/status/160000/video/2")
        self.assertEqual(recuperation.decrire_publication(source, infos),
                         ("Texte complet de la publication (vidéo 2)", "Kader", "2026-09-11"))
        long = recuperation.decrire_publication(source, {**infos, "description": "mot " * 200})[0]
        self.assertLessEqual(len(long), 201)


    def test_choix_de_la_video(self):
        source = coeur.lire_source("https://x.com/k/status/160000")
        deux = {"entries": [{"id": "a"}, {"id": "b"}]}
        with self.assertRaises(recuperation.PlusieursVideos) as contexte:
            recuperation.choisir_video(source, deux)
        # Chaque vidéo proposée doit ensuite être acceptée telle quelle, sans nouveau découpage.
        choix = [recuperation.choisir_video(s, deux)["id"] for s in contexte.exception.sources]
        self.assertEqual(choix, ["a", "b"])
        self.assertEqual(recuperation.choisir_video(source, {"id": "seule"})["id"], "seule")
        with self.assertRaisesRegex(coeur.Echec, "ne contient pas de vidéo"):
            recuperation.choisir_video(source, {"entries": []})


class Exploration(unittest.TestCase):
    CHAINE = {"title": "Kader", "channel": "Kader", "entries": [
        {"title": "Kader - Vidéos", "entries": iter([
            {"id": ID, "title": "Une", "duration": 61},
            {"id": AUTRE, "title": "Bientôt", "live_status": "is_upcoming"},
            {"id": "UCautre-chose-qu-une-video"}, None])},
        {"title": "Kader - Shorts", "entries": iter([{"id": ID, "title": "Une"}, {"id": "aaaaaaaaaaa", "title": "[Private video]"}])}]}

    def test_onglets_d_une_chaine(self):
        compte = []
        with mock.patch("exploration.yt_dlp.YoutubeDL") as ydl:
            ydl.return_value.__enter__.return_value.extract_info.return_value = self.CHAINE
            titre, groupes = exploration.lister(coeur.lire_lien("https://www.youtube.com/@kader"), compte.append)
        self.assertEqual((titre, [g.titre for g in groupes]), ("Kader", ["Vidéos", "Shorts"]))
        # Vue dans deux onglets, une vidéo n'est proposée qu'une fois.
        self.assertEqual([[(v.source.cle, v.duree, v.empeche) for v in g.videos] for g in groupes], [
            [(f"youtube:{ID}", 61, ""), (f"youtube:{AUTRE}", None, "pas encore diffusée")],
            [("youtube:aaaaaaaaaaa", None, "privée ou supprimée")]])
        self.assertEqual(compte, [0, 1, 2, 3, 4])

    def test_liens_d_une_page(self):
        titre, videos = exploration.extraire(f"""<html><title> Mes
            cours </title><a href="https://youtu.be/{ID}?t=5"><b>Leçon</b> 1 &amp; 2</a>
            <a href="/contact">Contact</a> <a href="https://x.com/compte">Suivre</a>
            <a href="https://dropbox.com/status/1">non</a>
            <iframe src="//www.youtube-nocookie.com/embed/{AUTRE}?rel=0" title="Bande-annonce"></iframe>
            <a href="https://www.youtube.com/watch?v={ID}">https://youtu.be/{ID}</a>
            <script>{{"u":"https:\\/\\/x.com\\/abc\\/status\\/160000","v":"https://www.youtube.com/watch?v=aaaaaaaaaaa\\u0026t=1"}}</script>""")
        self.assertEqual(titre, "Mes cours")
        self.assertEqual([(v.source.cle, v.titre) for v in videos], [
            (f"youtube:{ID}", "Leçon 1 & 2"), (f"youtube:{AUTRE}", "Bande-annonce"),
            ("x:160000", ""), ("youtube:aaaaaaaaaaa", "")])

    def lire_page(self, code=200, genre="text/html", contenu=b""):
        reponse = mock.MagicMock(status_code=code, ok=code < 400, headers={"Content-Type": genre}, encoding=None)
        reponse.__enter__.return_value = reponse
        reponse.iter_content.return_value = [contenu]
        with mock.patch("exploration.SessionPatiente.get", return_value=reponse):
            return exploration.lister(coeur.lire_lien("https://exemple.fr/"))

    def test_pages_illisibles(self):
        for arguments, raison in (((403,), "refuse d'être lu"), ((404,), "introuvable"), ((500,), "erreur"),
                                  ((200, "application/pdf"), "un fichier"), ((200, "text/html", b"<p>rien"), "aucun lien")):
            with self.subTest(raison), self.assertRaisesRegex(coeur.Echec, raison):
                self.lire_page(*arguments)
        self.assertEqual(self.lire_page(contenu=f"youtu.be //youtu.be/{ID}".encode())[0], "https://exemple.fr/")


class Transcription(unittest.TestCase):
    def test_temps_restant(self):
        for ecoule, part, attendu in ((5, 0.5, ""), (60, 0.01, ""), (60, 0.9, "moins d'une minute"),
                                      (600, 0.5, "environ 10 min"), (1200, 0.2, "environ 1 h 20")):
            self.assertIn(attendu, recuperation.temps_restant(ecoule, part))

    def suivre(self, code, *lignes):
        processus = mock.Mock(stdout=[ligne + "\n" for ligne in lignes])
        processus.wait.return_value = code
        self.vu = []
        with mock.patch("vocal.subprocess.Popen", return_value=processus):
            resultat = vocal._suivre(["moteur"], 10, lambda part, phrase: self.vu.append((part, phrase)))
        processus.kill.assert_called()
        return resultat

    def test_lecture_des_phrases(self):
        lignes = ("whisper_init: bruit technique",
                  "whisper_full_with_state: auto-detected language: fr (p = 0.99)",
                  "[00:00:00.000 --> 00:00:02.500]   Bonjour à tous.",
                  "[00:00:02.500 --> 00:00:04.000]   .",
                  "[01:00:05.250 --> 01:00:06.000]   [Musique]")
        self.assertEqual(self.suivre(0, *lignes), ("fr", [(0, "Bonjour à tous."), (3605.25, "[Musique]")]))
        self.assertEqual(self.vu, [(0.25, "Bonjour à tous."), (0.4, "."), (1, "[Musique]")])
        self.assertIsNone(self.suivre(1, *lignes))

    def test_choix_du_moteur(self):
        for presente, attendu in ((True, 2), (False, 1)):
            with mock.patch("vocal.CARTE_GRAPHIQUE", mock.Mock(**{"exists.return_value": presente})):
                moteurs = list(vocal._moteurs("son.wav"))
            self.assertEqual(len(moteurs), attendu)
            self.assertTrue(moteurs[-1][1].endswith("vocal.py"))  # le processeur, toujours en dernier

    def test_moteur_de_secours_de_l_executable(self):
        with mock.patch("vocal.coeur.EXECUTABLE", True), mock.patch("vocal.sys.executable", "T.exe"):
            self.assertEqual(list(vocal._moteurs("son.wav"))[-1], ["T.exe", "--processeur", "son.wav"])

    def test_heure_du_processeur(self):
        ligne = f"[{vocal._heure(0)} --> {vocal._heure(360525)}]  x"
        self.assertEqual(vocal._secondes(*vocal.PHRASE.match(ligne).groups()[4:8]), 3605.25)

    def transcrire(self, *resultats):
        with mock.patch("vocal._extraire_son", return_value=10), \
                mock.patch("vocal._moteurs", return_value=["carte", "processeur"]), \
                mock.patch("vocal._suivre", side_effect=resultats) as suivre:
            try:
                return vocal.transcrire("a.mp4")
            finally:
                self.moteurs = [appel.args[0] for appel in suivre.call_args_list]

    def test_le_processeur_prend_le_relais(self):
        self.assertEqual(self.transcrire(("fr", [])), ("fr", []))
        self.assertEqual(self.moteurs, ["carte"])
        self.assertEqual(self.transcrire(None, ("fr", [(0, "x")])), ("fr", [(0, "x")]))
        self.assertEqual(self.moteurs, ["carte", "processeur"])
        with self.assertRaisesRegex(coeur.Echec, "avant la fin"):
            self.transcrire(None, None)


class Erreurs(unittest.TestCase):
    def test_explications(self):
        hors_ligne_ytdlp = DownloadError("x", (None, ExtractorError("x", cause=TransportError("dns")), None))
        reponse_429 = requests.HTTPError("429 Client Error: Too Many Requests for url")
        for erreur, attendu, bloque in (
            (requests.ConnectionError("getaddrinfo failed"), "pas de connexion", False),
            (requests.ReadTimeout(), "pas de connexion", False),
            (hors_ligne_ytdlp, "pas de connexion", False),
            (yta.IpBlocked(ID), "YouTube limite", True),
            (yta.YouTubeRequestFailed(ID, reponse_429), "YouTube limite", True),
            (DownloadError("Sign in to confirm you’re not a bot"), "YouTube limite", True),
            (yta.VideoUnavailable(ID), "introuvable", False),
            (yta.VideoUnplayable(ID, "This video is private", []), "privée", False),
            (yta.VideoUnplayable(ID, "This video has been removed by the uploader", []), "introuvable", False),
            (yta.VideoUnplayable(ID, "Join this channel to get access to members-only content", []), "membres", False),
            (yta.VideoUnplayable(ID, "This live event will begin in 2 hours.", []), "pas encore commencé", False),
            (yta.AgeRestricted(ID), "adultes", False),
            (yta.TranscriptsDisabled(ID), "pas de sous-titres", False),
            (DownloadError("ERROR: [twitter] 20: No video could be found in this tweet"), "ne contient pas de vidéo", False),
            (DownloadError("ERROR: [LinkedIn] 1: Unable to extract video"), "sans compte LinkedIn", False),
            (DownloadError("ERROR: [LinkedIn] 1: Unable to download webpage: HTTP Error 999"), "HTTP Error 999", False),
            (PermissionError(13, "refusé"), "ouvert dans un autre programme", False),
            (ZeroDivisionError("bug"), "erreur imprévue", False),
        ):
            with self.subTest(erreur=repr(erreur)[:80]):
                echec = recuperation.expliquer(erreur)
                self.assertIn(attendu, str(echec))
                self.assertEqual(isinstance(echec, recuperation.Bloque), bloque)


class Recuperation(AvecDossier):
    """Le parcours complet d'une vidéo YouTube, avec un faux YouTube."""

    def setUp(self):
        super().setUp()
        self.lister = self.remplacer("recuperation.yta.YouTubeTranscriptApi").return_value.list
        self.lister.return_value = [piste("fr", True)]
        self.infos = {"title": "Un titre", "channel": "Une chaîne", "upload_date": "20260417",
                      "formats": [{"language": "fr-FR", "language_preference": 10}]}
        self.lire_infos = self.remplacer("recuperation.lire_infos", return_value=self.infos)
        self.pause = self.remplacer("recuperation.time.sleep")

    def test_succes(self):
        chemin = recuperation.recuperer(youtube(), self.dossier)
        self.lister.assert_called_with(ID)
        self.assertEqual(chemin.name, "2026-04-17 - Une chaîne - Un titre.txt")
        self.assertIn("\n\n[00:00] bonjour\n", chemin.read_text(encoding="utf-8"))

    def test_reponse_incomplete_puis_complete(self):
        self.lister.return_value = [piste("en-US", True), piste("fr-FR", True)]
        incomplete = {**self.infos, "title": "A title", "formats": []}
        self.lire_infos.side_effect = [incomplete, self.infos]
        texte = recuperation.recuperer(youtube(), self.dossier).read_text(encoding="utf-8")
        self.assertIn("Titre : Un titre\n", texte)
        self.assertIn("Langue : fr-FR (automatique)", texte)
        self.lire_infos.side_effect = [incomplete] * 3
        with self.assertRaisesRegex(coeur.Echec, "Réessaie plus tard"):
            recuperation.recuperer(youtube(AUTRE), self.dossier)

    def test_deux_videos_au_meme_nom(self):
        recuperation.recuperer(youtube(), self.dossier)
        recuperation.recuperer(youtube(AUTRE), self.dossier)
        self.assertEqual(self.noms(), [f"2026-04-17 - Une chaîne - Un titre [{AUTRE}].txt",
                                       "2026-04-17 - Une chaîne - Un titre.txt"])

    def test_fichiers_du_pc_au_meme_nom(self):
        self.remplacer("recuperation._ecouter", return_value=("fr", [(0, "x")]))
        self.remplacer("recuperation.vocal.informations", return_value=None)
        with tempfile.TemporaryDirectory() as medias:
            for dossier in ("a/live", "b/live", "c/live"):
                media = Path(medias, dossier, "Replay.mp4")
                media.parent.mkdir(parents=True)
                media.touch()
                recuperation.recuperer(coeur.lire_fichier(media), self.dossier)
        debut = "date inconnue - Fichier du PC - Replay"
        self.assertEqual(self.noms(), [f"{debut} [2].txt", f"{debut} [live].txt", f"{debut}.txt"])

    def test_remplacement_accepte(self):
        ancien = self.dossier / "mon nom.txt"
        ancien.write_text("vieux", encoding="utf-8")
        recuperation.recuperer(youtube(), self.dossier, remplacer=ancien)
        self.assertEqual(self.noms(), ["mon nom.txt"])
        self.assertIn("bonjour", ancien.read_text(encoding="utf-8"))

    def test_aucun_fichier_sans_parole(self):
        for reponse in ({"side_effect": yta.TranscriptsDisabled(ID)},
                        {"side_effect": None, "return_value": [piste("fr", True, [(0, " ")])]}):
            self.lister.configure_mock(**reponse)
            with self.assertRaisesRegex(coeur.Echec, "Aucun fichier créé"):
                recuperation.recuperer(youtube(), self.dossier)
        self.assertEqual(self.noms(), [])

    def test_reseau_instable_puis_retabli(self):
        self.lister.side_effect = [requests.ConnectionError(), requests.ReadTimeout(), [piste("fr", True)]]
        self.assertTrue(recuperation.recuperer(youtube(), self.dossier).exists())
        self.assertEqual(self.pause.call_count, 2)

    def test_blocage_ailleurs_que_youtube(self):
        recette = mock.Mock(side_effect=DownloadError("ERROR: [twitter] HTTP Error 429: Too Many Requests"))
        with mock.patch.dict(recuperation.RECETTES, x=recette):
            with self.assertRaisesRegex(coeur.Echec, "^X limite") as contexte:
                recuperation.recuperer(coeur.lire_source("https://x.com/a/status/160000"), self.dossier)
        self.assertNotIsInstance(contexte.exception, recuperation.Bloque)

    def test_page_incomplete_puis_bonne(self):
        self.lister.side_effect = [DownloadError("ERROR: [LinkedIn] 1: Unable to extract video"), [piste("fr", True)]]
        self.assertTrue(recuperation.recuperer(youtube(), self.dossier).exists())

    def test_hors_ligne(self):
        self.lister.side_effect = requests.ConnectionError()
        with self.assertRaisesRegex(coeur.Echec, "pas de connexion"):
            recuperation.recuperer(youtube(), self.dossier)
        self.assertEqual(self.lister.call_count, recuperation.ESSAIS)

    def test_n_insiste_pas_si_youtube_bloque(self):
        self.lister.side_effect = yta.RequestBlocked(ID)
        with self.assertRaises(recuperation.Bloque):
            recuperation.recuperer(youtube(), self.dossier)
        self.assertEqual(self.lister.call_count, 1)


class FileDAttente(AvecDossier):
    def setUp(self):
        super().setUp()
        self.transcripts = self.dossier / "transcripts"
        self.transcripts.mkdir()
        self.reponses, self.appels = {}, []
        for pause in ("PAUSE_ENTRE_VIDEOS", "PAUSE_LENTE"):
            self.remplacer(f"atelier.{pause}", new=0)
        self.atelier = self.nouvel_atelier()
        self.addCleanup(lambda: self.atelier.fermer())

    def nouvel_atelier(self):
        return atelier.Atelier(self.transcripts, self.dossier / "memoire.json", self.faux_recuperer)

    def faux_recuperer(self, source, dossier, remplacer, suivi):
        self.appels.append(source.cle)
        suivi("étape", titre="Un titre")
        reponse = self.reponses.get(source.cle)
        if callable(reponse):
            reponse(suivi)
        elif reponse:
            raise reponse
        chemin = remplacer or dossier / f"{source.numero}.txt"
        coeur.ecrire(chemin, coeur.composer(video(source=source), [(0, "x")]), bool(remplacer))
        return chemin

    def attendre(self, condition):
        fin = time.time() + 5
        while not condition():
            self.assertLess(time.time(), fin, f"trop long : {self.atelier.etat()['taches']}")
            time.sleep(0.01)

    def etats(self):
        return {t["cle"]: t["etat"] for t in self.atelier.etat()["taches"]}

    def test_un_echec_n_arrete_pas_les_autres(self):
        self.reponses[f"youtube:{ID}"] = coeur.Echec("raison claire.")
        self.atelier.ajouter([youtube(), youtube(AUTRE)])
        self.atelier.demarrer()
        self.attendre(lambda: self.etats() == {f"youtube:{ID}": "echec"})
        self.assertEqual(self.atelier.etat()["taches"][0]["message"], "raison claire.")
        self.assertEqual([t["cle"] for t in self.atelier.bibliotheque()], [f"youtube:{AUTRE}"])
        self.reponses.clear()
        self.atelier.relancer_echecs()
        self.attendre(lambda: not self.etats())

    def test_blocage_youtube_met_en_pause_sans_insister(self):
        x = coeur.lire_source("https://x.com/a/status/160000")
        self.reponses[f"youtube:{ID}"] = recuperation.Bloque("bloqué")
        self.atelier.ajouter([youtube(), youtube(AUTRE), x])
        self.atelier.demarrer()
        self.attendre(lambda: self.atelier.etat()["pause_youtube"] and x.cle not in self.etats())
        time.sleep(0.1)
        # Une seule demande à YouTube ; les deux vidéos attendent, X n'est pas concerné.
        self.assertEqual(sorted(self.appels), [x.cle, f"youtube:{ID}"])
        self.assertEqual(self.etats(), {f"youtube:{ID}": "attente", f"youtube:{AUTRE}": "attente"})
        self.assertAlmostEqual(self.atelier.etat()["pause_youtube"] - time.time(), 30 * 60, delta=5)

        # L'attente est gardée après une fermeture, et s'allonge si YouTube bloque encore.
        self.atelier.fermer()
        self.atelier = self.nouvel_atelier()
        self.assertEqual(len(self.etats()), 2)
        self.atelier.demarrer()
        self.atelier.reprendre_youtube()
        self.attendre(lambda: (self.atelier.etat()["pause_youtube"] or 0) - time.time() > 59 * 60)
        self.reponses.clear()
        self.atelier.reprendre_youtube()
        self.attendre(lambda: not self.etats())
        self.assertIsNone(self.atelier.etat()["pause_youtube"])

    def test_attente_jamais_plus_d_une_heure(self):
        self.reponses[f"youtube:{ID}"] = recuperation.Bloque("bloqué")
        def bloquer_apres(recues):
            self.atelier._pause["recues"] = recues
            self.atelier._traiter(atelier.Tache(youtube(), etat="cours"))
            return round((self.atelier._pause["jusqu_a"] - time.time()) / 60)
        self.assertEqual([bloquer_apres(n) for n in (0, 0, 0, 1, 0)], [30, 60, 60, 30, 60])
        self.assertIn("bloqué", (self.dossier / "erreurs.log").read_text(encoding="utf-8"))
        # Une longue attente gardée par une ancienne version est raccourcie.
        self.atelier._pause["jusqu_a"] = time.time() + 4 * 3600
        self.atelier.ajouter([youtube()])
        self.assertLess(self.nouvel_atelier()._pause["jusqu_a"] - time.time(), 3601)

    def test_video_refusee_deux_fois_laisse_passer_les_autres(self):
        self.remplacer("atelier.RECUL_APRES_BLOCAGE", new=2)
        self.atelier.ajouter([youtube(f"video{n:06d}") for n in range(4)])
        a, b, c, d = self.etats()
        self.reponses[a] = recuperation.Bloque("bloqué")
        for attendu in ([a, b, c, d], [b, c, a, d]):
            self.atelier._traiter(self.atelier._taches[a])
            self.assertEqual(list(self.etats()), attendu)
        self.assertTrue(self.atelier.occupe())
        self.atelier.retirer_tout("attente")
        self.assertFalse(self.atelier.occupe())

    def test_ordre_et_retrait_de_l_attente(self):
        self.atelier.ajouter([youtube(f"video{n:06d}") for n in range(4)])
        a, b, c, d = self.etats()
        self.atelier._taches[b].etat = "cours"
        self.atelier.passer_devant([d, c, "youtube:inconnue"])
        self.assertEqual(list(self.etats()), [d, c, a, b])
        self.atelier.retirer_attente([a, b])
        self.assertEqual(list(self.etats()), [d, c, b])  # celle en cours reste

    def test_changer_de_dossier(self):
        self.remplacer("fenetre.REGLAGES", new=self.dossier / "reglages.json")
        self.remplacer("fenetre.DOSSIER", new=self.transcripts)
        self.assertEqual(fenetre.dossier_choisi(), self.transcripts)
        nouveau = self.dossier / "Été"
        pont = fenetre.Pont(self.atelier)
        self.assertIn("Impossible", pont._changer_dossier(str(nouveau)))  # n'existe pas
        self.assertEqual(self.atelier.dossier, self.transcripts)
        nouveau.mkdir()
        self.assertEqual(pont._changer_dossier(str(nouveau)), "")
        self.assertEqual(fenetre.dossier_choisi(), nouveau)
        self.atelier.ajouter([youtube()])
        self.atelier.demarrer()
        self.attendre(lambda: not self.etats())
        self.assertEqual([f.name for f in nouveau.iterdir()], [f"{ID}.txt"])
        self.assertEqual(list(self.transcripts.iterdir()), [])

    def test_dossier_debranche_fait_attendre(self):
        self.transcripts.rmdir()
        self.atelier.ajouter([youtube()])
        self.atelier.demarrer()
        time.sleep(0.1)
        self.assertEqual((self.appels, self.etats()), ([], {f"youtube:{ID}": "attente"}))
        self.assertTrue(self.atelier.etat()["dossier_absent"])

    def test_deja_enregistree_attend_une_decision(self):
        ancien = self.transcripts / "ancien.txt"
        ancien.write_text(f"Titre : Vieux\nLien : youtu.be/{ID}?t=3\n\ntexte collé à la main", encoding="utf-8")
        self.atelier.demarrer()
        self.atelier.ajouter([youtube()])
        time.sleep(0.05)
        self.assertEqual(self.etats(), {f"youtube:{ID}": "existe"})
        self.assertIn("à la main", ancien.read_text(encoding="utf-8"))
        self.atelier.relancer([f"youtube:{ID}"])
        self.attendre(lambda: not self.etats())
        self.assertIn("[00:00] x", ancien.read_text(encoding="utf-8"))
        self.assertEqual(len(list(self.transcripts.iterdir())), 1)

    def test_retirer_pendant_le_travail(self):
        def longue(suivi):
            while True:
                suivi("transcription", part=0.5, phrase="…")
                time.sleep(0.01)

        self.reponses[f"youtube:{ID}"] = longue
        self.atelier.ajouter([youtube()])
        self.atelier.demarrer()
        self.attendre(lambda: self.etats() == {f"youtube:{ID}": "cours"})
        self.atelier.retirer(f"youtube:{ID}")
        self.attendre(lambda: not self.etats())
        self.assertEqual(list(self.transcripts.iterdir()), [])

    def test_publication_avec_plusieurs_videos(self):
        x = coeur.lire_source("https://x.com/a/status/160000")
        deux = [coeur.lire_source(f"{x.lien}/video/{n}") for n in (1, 2)]
        self.reponses[x.cle] = recuperation.PlusieursVideos(deux)
        self.atelier.ajouter([x])
        self.atelier.demarrer()
        self.attendre(lambda: len(self.atelier.bibliotheque()) == 2 and not self.etats())

    def test_chaine_entiere(self):
        (self.transcripts / "deja.txt").write_text(f"Titre : t\nLien : https://youtu.be/{ID}\n\nx", encoding="utf-8")
        numeros = [f"video{n:06d}" for n in range(30)]
        videos = [exploration.Trouvee(youtube(n), f"Titre {n}") for n in [ID, *numeros]]
        pont = fenetre.Pont(self.atelier)
        with mock.patch("exploration.lister", side_effect=[("Kader", [exploration.Groupe("Vidéos", videos)]),
                                                           coeur.Echec("raison claire.")]):
            bonne, ratee = pont.explorer(["https://www.youtube.com/@kader", "https://exemple.fr/"])
        self.assertEqual(ratee["erreur"], "raison claire.")
        vues = bonne["groupes"][0]["videos"]
        self.assertEqual([v["empeche"] for v in vues[:2]], ["déjà enregistrée", ""])

        # Seules les vidéos montrées peuvent être ajoutées, avec leur titre.
        self.assertEqual(pont.ajouter_trouvees([v["cle"] for v in vues[1:]] + ["youtube:inconnue"]), 30)
        self.assertEqual(self.atelier.etat()["taches"][0]["titre"], "Titre video000000")
        self.atelier.demarrer()
        self.attendre(lambda: not self.etats())
        self.assertEqual(len(self.atelier.bibliotheque()), 31)

    def test_rythme_lent_jusqu_a_la_fin_d_une_longue_liste(self):
        self.remplacer("atelier.PAUSE_ENTRE_VIDEOS", new=5)
        self.remplacer("atelier.PAUSE_LENTE", new=45)
        suivante = self.atelier._pause_suivante
        self.atelier.ajouter([youtube()])
        self.assertEqual(suivante(), 5)
        self.atelier.ajouter([youtube(f"video{n:06d}") for n in range(12)])
        self.assertEqual(suivante(), 45)
        for n in range(12):
            self.atelier.retirer(f"youtube:video{n:06d}")
        self.assertEqual(suivante(), 45)  # il en reste une : on ne réaccélère pas
        self.atelier._pause["jusqu_a"] = time.time() + 60
        self.assertEqual(suivante(), 0)
        self.atelier._pause["jusqu_a"] = 0
        self.atelier.retirer_tout("attente")
        self.assertEqual(suivante(), 5)

    def test_nouvelle_liste_arrete_l_ancienne(self):
        pont = fenetre.Pont(self.atelier)

        def lister(page, suivi):
            pont.annuler_exploration()
            suivi(1)

        with mock.patch("exploration.lister", side_effect=lister):
            self.assertIsNone(pont.explorer(["https://www.youtube.com/@kader"]))

    def test_vider_l_attente(self):
        self.reponses[f"youtube:{ID}"] = coeur.Echec("raison.")
        self.atelier.ajouter([youtube()])
        self.atelier.demarrer()
        self.attendre(lambda: self.etats() == {f"youtube:{ID}": "echec"})
        self.atelier.fermer()
        self.atelier.ajouter([youtube(AUTRE), youtube("bbbbbbbbbbb")])
        self.atelier.retirer_tout("attente")
        self.assertEqual(self.etats(), {f"youtube:{ID}": "echec"})
        self.atelier.retirer_tout("echec")
        self.assertEqual(self.etats(), {})

    def test_memoire_abimee(self):
        (self.dossier / "memoire.json").write_text("{pas du json", encoding="utf-8")
        self.assertEqual(self.nouvel_atelier().etat()["taches"], [])

    def test_etat_inchange(self):
        self.assertIsNone(self.atelier.etat(self.atelier.etat()["version"]))

    def test_la_fenetre_ne_lit_que_les_transcripts(self):
        (self.dossier / "secret.txt").write_text("Titre : t\n", encoding="utf-8")
        (self.transcripts / "a.txt").write_text("Titre : t\n\ntexte", encoding="utf-8")
        pont = fenetre.Pont(self.atelier)
        self.assertIn("texte", pont.lire("a.txt"))
        self.assertIsNone(pont.lire("..\\secret.txt"))


if __name__ == "__main__":
    unittest.main()
