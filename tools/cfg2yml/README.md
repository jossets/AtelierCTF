# cfg2yml

Convertit les anciens `challenges.cfg` vers `set.yml` + `challenge.yml` + `README.fr.md` (format décrit dans
[docs/specs.md](../../docs/specs.md) §5).

```bash
python tools/cfg2yml/cfg2yml.py challs                       # essai à blanc : affiche le rapport, n'écrit rien
python tools/cfg2yml/cfg2yml.py challs --report rapport.md   # idem, rapport enregistré
python tools/cfg2yml/cfg2yml.py challs --out /tmp/converti   # écrit l'arborescence générée ailleurs
python tools/cfg2yml/cfg2yml.py challs --write               # écrit à côté des challenges.cfg (rien n'est écrasé)
python tools/cfg2yml/cfg2yml.py challs --write --force       # remplace les fichiers déjà générés
```

Dépendance : `PyYAML`. Tests : `python -m pytest tools/cfg2yml/tests`.

À relire après conversion (signalé dans le rapport) : variables d'adresse remplacées, flags dynamiques, boxes partagées
(`docker-compose.yml` sans clé `docker`), fichiers joints introuvables. Les traductions `README.en.md` sont à ajouter.
