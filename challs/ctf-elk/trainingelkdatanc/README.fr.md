Injecte le contenu du fichier proxifier.log via netcat sur le port 50000
```
cat proxifier.log | nc  localhost 50000
```

Utilise Discover pour liste les entrées.
http://localhost:5601/app/discover

Choisi le dataview: logs-*

Les données sont elles structurées ?
