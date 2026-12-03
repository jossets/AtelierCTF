# Atelier Metasploit — Challenges

Format compatible avec le moteur CTF ESNA. Les flags `OUTPUT{...}` représentent
des chaînes à retrouver dans la sortie d'une commande ; les autres sont des
flags à saisir dans le moteur.

> Note de compatibilité : les challenges 1–10 sont orientés découverte et
> énumération. Les challenges 11–14 sont des objectifs d'exploitation à
> implémenter/tester avec des émulateurs de protocole compatibles. Le conteneur
> livré dans ce ZIP ne prétend pas encore implémenter les protocoles SMB,
> MySQL ou DistCC ni les backdoors RCE. Voir README.md.

## Niveau 1 — Découverte

[Challenge_1]
name: Nmap
value: 20
category: Metasploit
description:
    Utilise nmap pour identifier le ports ouverts, et les services 

[Challenge_2]
name: FTP Detective
value: 20
category: Metasploit
flag: OUTPUT{vsFTPd 2.3.4}
description:
    Entre le nom du module de reconnaissance Metasploit que tu vas utiliser pour identifier
    la version du serveur FTP.  

[Challenge_2a]
name: FTP Detective
value: 20
category: Metasploit
flag: OUTPUT{vsFTPd 2.3.4}
description:
    Utilise un module de reconnaissance Metasploit pour identifier
    la version du serveur FTP. Configure RHOSTS et RPORT si nécessaire.

[Challenge_3]
name: SSH Detective
value: 20
category: Metasploit
flag: OUTPUT{OpenSSH}
description:
    Identifie la bannière SSH de la cible à l'aide d'un scanner
    de version Metasploit.

[Challenge_4]
name: HTTP Detective
value: 20
category: Metasploit
flag: OUTPUT{Apache}
description:
    Identifie le serveur web et sa version à l'aide des modules
    de reconnaissance HTTP.

[Challenge_5]
name: Module Hunter
value: 20
category: Metasploit
flag: OUTPUT{auxiliary/scanner/ftp/ftp_version}
description:
    Recherche le module Metasploit qui permet de détecter
    la version d'un serveur FTP. Entre son chemin complet.

## Niveau 2 — Énumération

[Challenge_6]
name: Anonymous FTP
value: 30
category: Metasploit
flag: ESNA_ftp_anonymous
description:
    Vérifie si le service FTP accepte l'utilisateur anonymous.
    Le service de démonstration est en lecture seule ; récupère
    le flag par le mécanisme FTP lorsqu'il est activé.

[Challenge_7]
name: SMB Explorer
value: 30
category: Metasploit
flag: ESNA_smb_shares
description:
    Énumère les partages SMB de la cible et identifie le partage
    de laboratoire. Challenge à activer après intégration d'un
    véritable serveur ou émulateur SMB compatible.

[Challenge_8]
name: Web Hunter
value: 30
category: Metasploit
flag: ESNA_web_directory
description:
    Utilise un scanner de répertoires HTTP pour découvrir
    /hidden/ puis consulte la page trouvée.

[Challenge_9]
name: MySQL Inspector
value: 30
category: Metasploit
flag: OUTPUT{MySQL}
description:
    Identifie le service de base de données. Le stub TCP fourni
    ne parle pas encore le protocole MySQL ; activer ce challenge
    après intégration d'un serveur/émulateur compatible.

[Challenge_10]
name: IRC Hunter
value: 30
category: Metasploit
flag: OUTPUT{UnrealIRCd 3.2.8.1}
description:
    Identifie le serveur IRC et sa version à partir de la réponse
    du service.

## Niveau 3 — Exploitation contrôlée

[Challenge_11]
name: FTP Backdoor
value: 50
category: Metasploit
flag: ESNA_ftp_exploited
description:
    Retrouve le module associé à la démonstration vsftpd 2.3.4.
    Utilise l'émulateur pédagogique prévu par l'enseignant.
    Le ZIP de base fournit uniquement le service FTP de découverte :
    la backdoor RCE n'est pas activée.

[Challenge_12]
name: IRC Backdoor
value: 50
category: Metasploit
flag: ESNA_irc_exploited
description:
    Identifie le module associé à la démonstration UnrealIRCd.
    L'émulateur IRC fourni permet l'identification, pas l'exécution
    de commandes distantes.

[Challenge_13]
name: DistCC Runner
value: 50
category: Metasploit
flag: ESNA_distcc_exploited
description:
    Identifie le service de compilation distante et le module
    correspondant. Le service livré est un stub d'identification,
    sans protocole DistCC ni exécution de commandes.

[Challenge_14]
name: Samba Trouble
value: 50
category: Metasploit
flag: ESNA_samba_exploited
description:
    Recherche le module d'exploitation Samba correspondant.
    Le port SMB livré est un stub TCP et ne réalise pas
    la négociation SMB.

[Challenge_15]
name: Payload Master
value: 50
category: Metasploit
flag: OUTPUT{cmd}
description:
    Consulte les payloads disponibles pour un module d'exploitation
    de laboratoire et identifie la famille de payload de commande.

## Niveau 4 — Sessions et environnement Metasploit

[Challenge_16]
name: Session Manager
value: 50
category: Metasploit
flag: OUTPUT{sessions}
description:
    Identifie la commande Metasploit qui affiche les sessions
    ouvertes.

[Challenge_17]
name: System Explorer
value: 50
category: Metasploit
flag: ESNA_system_explorer
description:
    Dans une session de laboratoire fournie par l'enseignant,
    identifie le système et l'utilisateur, puis récupère le flag.

[Challenge_18]
name: Background Job
value: 50
category: Metasploit
flag: OUTPUT{background}
description:
    Identifie la commande qui permet de placer une session
    interactive en arrière-plan.

[Challenge_19]
name: Database Operator
value: 50
category: Metasploit
flag: OUTPUT{services}
description:
    Utilise la base de données Metasploit et identifie la commande
    permettant d'afficher les services enregistrés.

[Challenge_20]
name: Metasploit Master
value: 100
category: Metasploit
flag: ESNA_metasploit_master
description:
    Challenge final : réalise une reconnaissance, identifie un
    service de laboratoire, documente le module choisi et restitue
    les preuves ainsi que les mesures correctives.
