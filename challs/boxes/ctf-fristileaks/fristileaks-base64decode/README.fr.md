Copiez/collez le contenu base64 dans un fichier data.base64.
Décodez ce fichier.
````
base64 -d data.base64 > data.raw
````
Identifiez le type de données.
````
file data.raw
````

Le flag est le type de fichier, en majuscule.
