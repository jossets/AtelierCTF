# R511 — Supervision de la sécurité


---

# 1. Introduction à la supervision de la sécurité

## 1.1 Définition

La **supervision de la sécurité** regroupe l’ensemble des outils et méthodes permettant :

* de collecter des journaux (logs),
* de surveiller l’activité d’un système d’information,
* de détecter des comportements anormaux ou malveillants,
* d’alerter les équipes de sécurité,
* de permettre la réaction à incident.

La supervision est une brique essentielle d’un **SOC (Security Operations Center)**.

## 1.2 Enjeux

* Réduction du **MTTD** (Mean Time To Detect)
* Réduction du **MTTR** (Mean Time To Respond)
* Conformité réglementaire (NIS2, ISO 27001, RGPD)
* Amélioration de la visibilité du SI
* Détection précoce des risques internes & externes

## 1.3 Supervision système vs réseau vs sécurité

* **Supervision système** : ressources, services, disponibilité
* **Supervision réseau** : trafic, performances, latence, disponibilité
* **Supervision de sécurité** : événements suspects, menaces, anomalies

---

# 2. Les sources de logs

Les logs constituent la matière première de toute supervision.

## 2.1 Principaux types de logs

* **Systèmes d’exploitation** : auth.log, journald, Event Viewer (Windows)
* **Équipements réseau** : routeurs, switches, firewalls
* **Applications métiers** : journaux applicatifs
* **Cloud** : journaux AWS, Azure, GCP
* **Équipements de sécurité** : IDS/IPS, proxy, antivirus/EDR, WAF, VPN

## 2.2 Structure d’un log

Un log est généralement composé de :

* Timestamp
* Niveau de gravité (critique, erreur, warning, info…)
* Source (machine, service)
* Message
* Données structurées (JSON, champs clés/valeurs)

## 2.3 Formats courants

* **Syslog (RFC 5424)**
* **JSON**
* **CEF / LEEF**
* **Log Windows XML**

## 2.4 Bonnes pratiques de gestion des journaux

* Centralisation
* Intégrité (hash, horodatage fiable)
* Rotation (logrotate)
* Archivage & rétention
* Gestion des permissions

---

# 3. Architectures de supervision

## 3.1 Modèle traditionnel

### Polling vs Push

* **Polling** : interrogation régulière d’un service
* **Push** : les agents envoient les données en temps réel

### SNMP

* Versions : 1, 2c, 3 (sécurisée)
* MIB / OID
* Utilisé pour la supervision technique

## 3.2 Supervision orientée sécurité

Objectif : identifier les menaces.

### Serveur Syslog

* Collecte centralisée
* Normalisation

### SIEM (Security Information and Event Management)

Un SIEM assure :

* Collecte
* Normalisation
* Indexation
* Corrélation
* Production d’alertes
* Visualisation (dashboards)
* Aide à l’investigation

Exemples d’architectures :

* Agent → Syslog → SIEM
* Cloud → API → SIEM

---

# 4. Panorama des outils

## 4.1 Solutions open source

### ELK / Elastic Stack

* Beats (agents)
* Logstash (ingestion)
* Elasticsearch (base de données)
* Kibana (visualisation)

### Graylog

* SIEM simple d’usage

### Wazuh

* Monitoring sécurité + détection d’intrusions + EDR léger

### Suricata / Zeek

* IDS réseau

## 4.2 Solutions professionnelles

* Splunk
* QRadar (IBM)
* Sentinel (Microsoft)
* ArcSight (Micro Focus)

---

# 5. Détection d’incidents

## 5.1 Détection par signature

* Correspond à une base d’IOCs
* Efficace pour les attaques connues

## 5.2 Détection comportementale

* Détection d’anomalies
* Baselines comportementales
* Machine learning

## 5.3 Cas d’usage (Use Cases) typiques

* Tentatives de brute force SSH
* Mouvements latéraux (SMB, RDP)
* Exécution anormale de commandes
* Privilege escalation
* Exfiltration de données
* Modification suspecte de fichiers sensibles

---

# 6. SOC : Security Operations Center

## 6.1 Rôles opérationnels

* **Analyste L1** : première détection, tri, qualification
* **Analyste L2** : investigation approfondie
* **Expert L3** : forensics, réponse à incident, tuning du SIEM

## 6.2 Processus & organisation

* Playbooks / runbooks
* Escalade
* Gestion d’incidents : phases (préparation, détection, analyse, confinement, éradication, retour d’expérience)

## 6.3 KPIs

typiques

* MTTD : Mean Time To Detect
* MTTR : Mean Time To Respond
* Nombre de faux positifs
* Taux de couverture des logs

---

# 7. Synthèse

La supervision de la sécurité est un élément essentiel de toute stratégie de cybersécurité. Elle permet :

* la visibilité du SI,
* la détection rapide des attaques,
* la rationalisation de la réponse à incident,
* et l’amélioration continue de la posture de sécurité.

Bien comprendre :

* les types de logs,
* le fonctionnement d’un SIEM,
* les cas d’usage de détection,
* et le rôle des équipes SOC.



