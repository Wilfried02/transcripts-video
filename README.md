# Transcripts vidéo

Programme Windows qui enregistre le texte d'une vidéo dans un fichier `.txt`, avec le minutage.
Il accepte YouTube (vidéo, playlist ou chaîne), X, LinkedIn, une page web et les vidéos du PC.

Le mode d'emploi est dans [LISEZ-MOI.txt](LISEZ-MOI.txt).

## Remettre le programme en marche sur un PC

1. Installer Python 3.11 ou plus récent.
2. Double-cliquer sur `transcripts.cmd` : il installe les bibliothèques, puis ouvre la fenêtre.
3. Le modèle de transcription (574 Mo) se télécharge la première fois qu'il faut transcrire du son.
4. Facultatif, pour une carte graphique NVIDIA : remettre dans `modeles/carte-graphique/` les
   fichiers décrits dans [ORIGINE.txt](modeles/carte-graphique/ORIGINE.txt). Sans eux, le
   processeur prend le relais, plus lentement.

Sans autre choix, les textes vont dans un dossier `transcripts`, deux niveaux au-dessus de celui-ci.

## Fabriquer l'exécutable Windows

```
.venv\Scripts\python.exe -m pip install --target .fabrication pyinstaller
.venv\Scripts\python.exe construire.py
```

Le résultat est le dossier `executable/Transcripts video` (2,2 Go avec les modèles et ffmpeg). Il
marche sans Python. Une nouvelle fabrication garde les réglages, la liste d'attente et les textes.
Avant de le distribuer, vérifier les licences de ffmpeg (GPL) et de NVIDIA cuBLAS.

## Ce qui n'est pas dans ce dépôt

Les modèles (1,7 Go), les transcripts et la liste d'attente restent sur le PC.

## Organisation du code

| Fichier | Rôle |
|---|---|
| `fenetre.py` | Ouvre la fenêtre et relie l'interface au programme |
| `interface/` | Ce qui s'affiche |
| `atelier.py` | File d'attente, pauses et reprises |
| `coeur.py` | Lecture des liens, format et nom des fichiers |
| `recuperation.py` | YouTube, X et LinkedIn |
| `exploration.py` | Liste des vidéos d'une chaîne, d'une playlist ou d'une page |
| `vocal.py` | Transcription du son sur le PC |
| `construire.py` | Fabrication de l'exécutable |
| `test_transcripts.py` | Tests : `.venv\Scripts\python.exe -m unittest` |
