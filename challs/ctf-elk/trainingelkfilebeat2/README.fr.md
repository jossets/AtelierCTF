**Installation**
```
mkdir ~/filebeat
cd ~/filebeat
curl -L -O https://artifacts.elastic.co/downloads/beats/filebeat/filebeat-8.15.3-amd64.deb
sudo dpkg -i filebeat-8.15.3-amd64.deb
```

**Configuration**_
```
/etc/filebeat/filebeat.yml
```
Les sections clés incluent :        
- Input : Définir les fichiers à surveiller. Exemple :
- Output : Spécifier où envoyer les logs (Logstash ou Elasticsearch)


filebeat.inputs:
- type: filestream
  id: my-apache-id
  enabled: true
  paths:
    - /var/log/apache2/*.log

output.elasticsearch:
  hosts: ["localhost:9200"]
  username: "elastic"
  password: "changeme"

**run**

Après configuration, Filebeat peut être démarré via la ligne de commande :
```
filebeat -e
```

Installer apache et curl
```
sudo apt install apache2
sudo apt install curl 
```

Générez des logs
    ```
curl http://localhost/aaa 
curl http://localhost/bbb
curl http://localhost/etc/passwd 
```
