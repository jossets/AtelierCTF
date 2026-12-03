Lancez l'instance du sujet, puis connectez-vous à Splunk : {{ box.main.url }}

- login : `admin`
- mot de passe : `admin123456`

Aide Splunk : https://docs.splunk.com/Documentation/Splunk/9.1.1/SearchTutorial/NavigatingSplunk

**Importer des données**

Format d'horodatage : `%d/%b/%Y:%H:%M:%S`
(aide : https://docs.splunk.com/Documentation/Splunk/9.1.1/Data/Configuretimestamprecognition?ref=hk)

Extraction des champs, séparés par des espaces :

```
ip remote_log_name userid date timezone request_method path request_version status length referrer user_agent session_id generation_time_micro virtual_host
```

Regex :

```
"(?P<ip>.*?) (?P<remote_log_name>.*?) (?P<userid>.*?) \[(?P<date>.*?)(?= ) (?P<timezone>.*?)\] \"(?P<request_method>.*?) (?P<path>.*?)(?P<request_version> HTTP/.*)?\" (?P<status>.*?) (?P<length>.*?) \"(?P<referrer>.*?)\" \"(?P<user_agent>.*?)\" (?P<session_id>.*?) (?P<generation_time_micro>.*?) (?P<virtual_host>.*)"g
```
