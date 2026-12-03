Vous êtes sur le compte du serveur web, et vous voulez passer root...
La méthodologie est toujours la même:
- Faire sudo -l, pour voir si on possède des droits privilégiés.
- Rechercher les fichiers lisibles dans tous les répertoires. Idéalement fichiers de config, sauvegardes,... 
- Chercher les fichiers avec un sticky bit.
- Chercher les process lancés par root qui lisent des fichiers sur lesquel nous avons les droits en écriture, ou qui ont des vulnérabilités connues.
- En toute fin, regarder la version du noyau Linux pour utiliser un exploit kernel, avec le risque de planter la machine.

Ici, nous allons utiliser un sticky bit.
```
find / -perm -u=s -type f 2>/dev/null  
```
On recherche un programme qui peut lancer des commandes shell : scp, vi, vim, lynx, mail, awk, find, less, man, ...
Le flag est le programme avec sticky bit que nous allons utiliser.

Il existe des scripts qui font cette énumération pour vous: LinEnum.sh, linuxprivchecker.py, unixprivesc.sh... Utile une fois que l'on sait quoi chercher.
