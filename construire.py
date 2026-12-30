"""Fabrique l'exécutable Windows, dans `executable/Transcripts video`.

    .venv\\Scripts\\python.exe -m pip install --target .fabrication pyinstaller
    .venv\\Scripts\\python.exe construire.py

Une nouvelle fabrication ne remplace que le programme : les modèles, les textes, la liste
d'attente et les réglages déjà présents à côté du .exe ne sont pas touchés.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ICI = Path(__file__).resolve().parent
NOM = "Transcripts video"  # sans accent : certains outils lisent mal les chemins accentués
SORTIE = ICI / "executable" / NOM


def ranger(source, destination):
    """Même fichier sous deux noms quand c'est possible : les 2 Go ne sont pas en double sur ce PC."""
    if destination.exists() and destination.stat().st_size == source.stat().st_size:
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.unlink(missing_ok=True)
    try:
        os.link(source, destination)
    except OSError:
        shutil.copy2(source, destination)


def principal():
    with tempfile.TemporaryDirectory(prefix="fabrication-") as travail:
        subprocess.run(
            [sys.executable, "-m", "PyInstaller", "--noconfirm", "--windowed", "--name", NOM,
             "--icon", str(ICI / "interface" / "logo.ico"),
             "--add-data", f"{ICI / 'interface'}{os.pathsep}interface",
             "--hidden-import", "_pywhispercpp",  # chargé seulement au moment de transcrire
             "--distpath", f"{travail}/sortie", "--workpath", f"{travail}/travail", "--specpath", travail,
             "--log-level", "WARN", str(ICI / "fenetre.py")],
            check=True, env={**os.environ, "PYTHONPATH": str(ICI / ".fabrication")})
        nouveau = Path(travail) / "sortie" / NOM
        SORTIE.mkdir(parents=True, exist_ok=True)
        if (SORTIE / "_internal").exists():
            shutil.rmtree(SORTIE / "_internal")
        shutil.move(nouveau / "_internal", SORTIE / "_internal")
        shutil.copy2(nouveau / f"{NOM}.exe", SORTIE)
    for fichier in (ICI / "modeles").rglob("*"):
        if fichier.is_file() and fichier.suffix not in (".verrou", ".partiel"):
            ranger(fichier, SORTIE / fichier.relative_to(ICI))
    for outil in ("ffmpeg.exe", "ffprobe.exe"):
        if trouve := shutil.which(outil):
            ranger(Path(trouve).resolve(), SORTIE / "ffmpeg" / outil)
        else:
            print(f"Attention : {outil} introuvable, les vidéos sans sous-titres ne marcheront pas.")
    shutil.copy2(ICI / "LISEZ-MOI.txt", SORTIE)
    print(SORTIE)


if __name__ == "__main__":
    principal()
