Installer splunk
```
docker pull splunk/splunk:latest
docker run -d -p 8000:8000 -e "SPLUNK_START_ARGS=--accept-license" -e "SPLUNK_GENERAL_TERMS=--accept-sgt-current-at-splunk-com" -e "SPLUNK_PASSWORD=Superpassword101$" --name splunk splunk/splunk:latest
```

Consultez les logs 
```
docker logs splunk
```
Connectez vous à l'interface en http://localhost:8000 avec admin:Superpassword101$


Aide: https://docs.splunk.com/Documentation/Splunk/10.0.2/SearchTutorial/NavigatingSplunk
