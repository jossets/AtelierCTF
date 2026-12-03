# Conformité réglementaire : NIS2, ISO 27001 et RGPD

Ce document présente les principales réglementations et normes liées à la sécurité des systèmes d’information. 

---

# 1. Directive NIS2

La directive **NIS2** (Network and Information Security 2), adoptée en 2023, renforce les exigences de cybersécurité pour les organisations opérant dans des secteurs critiques.

## 1.1 Objectifs

* Améliorer le niveau global de cybersécurité dans l’Union Européenne
* Harmoniser les obligations entre États membres
* Étendre les secteurs et entreprises concernés

## 1.2 Organismes concernés

La directive distingue deux catégories :

* **Entités essentielles** (énergie, transport, santé, eau, infrastructures numériques…)
* **Entités importantes** (services numériques, gestion des déchets, industrie manufacturière…)

## 1.3 Obligations principales

* Mise en place de mesures techniques et organisationnelles (analyse de risques, pare-feu, supervision, gestion des vulnérabilités, chiffrement…)
* Obligations de **détection** et **notification d’incidents** :

  * Alerte préliminaire en 24 h
  * Rapport intermédiaire 72 h
  * Rapport final sous 1 mois
* Gestion de crise et continuité d’activité
* Sécurité de la chaîne d’approvisionnement
* Gouvernance : responsabilité directe des dirigeants

## 1.4 Sanctions

* Jusqu’à **10 millions d’euros** ou **2 % du CA mondial** pour les entités essentielles.

---

# 2. ISO/IEC 27001

La norme **ISO/IEC 27001** est un standard international permettant de mettre en place un **SMSI (Système de Management de la Sécurité de l’Information)**.

## 2.1 Objectifs

* Protéger la **confidentialité**, **intégrité** et **disponibilité** de l'information
* Mettre en œuvre une démarche d'amélioration continue
* Réduire les risques liés aux systèmes d’information

## 2.2 Principes clés

* Analyse de risques (ISO 27005)
* Mise en place de **mesures de sécurité** adaptées (Annexe A — 93 contrôles classés en 4 thèmes : organisation, humains, physiques, technologiques)
* Documentation et preuves d'application des mesures

## 2.3 Contrôles pertinents pour la supervision

Quelques exemples :

* **A.5.7 — Journalisation des évènements**
* **A.5.8 — Protection des journaux**
* **A.5.9 — Surveillance de la sécurité**
* **A.8 — Gestion des incidents de sécurité**

## 2.4 Certification

* Réalisée par un organisme accrédité
* Valable 3 ans avec audits de surveillance annuels

---

# 3. RGPD (Règlement Général sur la Protection des Données)

Le **RGPD** régit la collecte, le traitement et la protection des données personnelles dans l’UE.

## 3.1 Objectifs

* Protéger les données personnelles des citoyens européens
* Encadrer leur traitement et leur conservation
* Renforcer la transparence et les droits des personnes

## 3.2 Principes clés

* Licéité, loyauté et transparence
* Minimisation des données
* Exactitude
* Limitation de conservation
* Sécurité du traitement

## 3.3 Obligations des organisations

* Désigner un **DPO** pour certains organismes
* Réaliser des **analyses d'impact (AIPD/DPIA)** pour les traitements sensibles
* Documenter les traitements (registre)
* Sécuriser les données (techniquement et organisationnellement)
* Notifier les violations de données personnelles :

  * Désignation de l'autorité (ex : CNIL)
  * Notification sous **72 h**

## 3.4 Impact sur la supervision

* Les journaux peuvent contenir des données personnelles (IP, identifiants…)
* Nécessité de :

  * Définir une base légale du traitement
  * Limiter la durée de conservation
  * Restreindre les accès aux logs
  * Anonymiser/pseudonymiser si nécessaire

## 3.5 Sanctions

* Jusqu’à **20 millions d’euros** ou **4 % du CA mondial**.

---

# 4. Synthèse comparative

| Élément                  | NIS2                            | ISO 27001                        | RGPD                                |
| ------------------------ | ------------------------------- | -------------------------------- | ----------------------------------- |
| Nature                   | Directive européenne            | Norme internationale             | Règlement européen                  |
| Objectif                 | Cybersécurité sectorielle       | Management global de la SSI      | Protection des données personnelles |
| Obligations              | Techniques + organisationnelles | Mesures contrôles + preuves      | Gouvernance + protection données    |
| Notification d’incidents | Oui (24h/72h)                   | Non, sauf exigence contractuelle | Oui (72h, si données personnelles)  |
| Certification possible ? | Non                             | Oui                              | Non                                 |

---

# 5. Conclusion

La conformité réglementaire est un pilier essentiel de la sécurité. Elle impose :

* des pratiques robustes (ISO 27001),
* des obligations de supervision et de réaction rapide (NIS2),
* une gestion rigoureuse des données personnelles (RGPD).

Ces cadres légaux et normatifs sont complémentaires et structurent la gouvernance de sécurité des organisations modernes.
