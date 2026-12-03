Utilisez Splunk pour analyser le trafic HTTP

Importer des données

Format d'horodatage: %d/%b/%Y:%H:%M:%S
Help: https://docs.splunk.com/Documentation/Splunk/10.0.2/Data/Configuretimestamprecognition?ref=hk


Extraction des champs
Séparation par des Espaces
ip remote_log_name userid date timezone request_method path request_version status length referrer user_agent session_id generation_time_micro virtual_host

Regex:
"(?P.?) (?P.?) (?P.?) \[(?P.?)(?= ) (?P.?)\] \"(?P.?) (?P.?)(?P HTTP/.)?\" (?P.?) (?P.?) \"(?P.?)\" \"(?P.?)\" (?P.?) (?P.?) (?P.*)"g

HTTP en Général
- IP les plus présentes
- Url les plus sollicitées
- Nombre d'évènement en 200 et 400
- IP avec le plus de 404 

Votre appli
- Ses endpoints en erreur
- Les IP avec des mix errreurs et 200

Comment établir un tableau de bord permettant de détecter
- utilisateur légitime
- scanner génériques
- scanner reussissant à exploiter le service après des tentatives
