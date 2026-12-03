Find est le suid bit le plus simple à utiliser.
La commande suivante va chercher un fichier dans le répertoire courant, et si elle en trouve un, elle ouvre un shell.
```
find . -exec '/bin/sh' \;
```
Comme find possède un suid bit, il fonctionne sous le compte root.
Vous pouvez aller chercher le flag root en /root/xxx...
Le flag est l'id twitter de l'auteur.
