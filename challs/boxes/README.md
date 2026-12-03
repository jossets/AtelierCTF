# boxes

Quatre VM VulnHub volontairement vulnérables (`ctf-dc1`, `ctf-dc4`, `ctf-fristileaks`, `ctf-mrrobot`), importées depuis
des OVA et lancées via VMware sur l'hôte `yoloctf.org` — pas de conteneurs Docker, pas d'agent, pas de `box`/`boxes`
dans leurs `set.yml`.

## Accès

Décision du 2026-12-03 : les étudiants installent une VM Kali sur leur propre poste de travail, dans un réseau
« host » partagé avec la VM visée, et l'attaquent directement depuis cette Kali. La plateforme ne sert qu'à afficher
les énoncés et valider les flags soumis — elle ne gère ni le réseau, ni l'accès à la VM, ni son démarrage.

L'enseignant démarre/arrête chaque VM à la main (`VBoxManage`/`vmrun` suivant l'hyperviseur) et communique son
adresse aux étudiants. Voir chaque `set.yml` pour le détail.

## Flags à réponses multiples

Plusieurs challenges (`ctf-mrrobot`, `ctf-dc1`) acceptent plusieurs réponses alternatives (variantes de casse,
avec/sans slash ou `$`…) : `validation.flag` y est une liste plutôt qu'une chaîne (voir `docs/specs.md` §5.3,
support ajouté le 2026-12-03 dans `tools/cfg2yml` et `platform/web/app/play.py`).

## Point en attente

`ctf-fristileaks/fristileaks-webshell/challenge.yml` dépend d'un fichier `yopwebshell.php` de l'ancienne plateforme
qui n'a pas été retrouvé : un TODO est noté dans le `challenges.cfg` et le README du challenge. À recréer ou
remplacer avant d'ouvrir ce challenge aux étudiants.
