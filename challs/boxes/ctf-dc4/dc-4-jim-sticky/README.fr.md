Faire une recherche des fichiers ayant un sticky bit activé.
````
find / -perm -4000 -exec ls -adl {} \; 2>/dev/null
````
Un des fichiers ayant le sticky bit, se trouve dans le répertoire de jim. 
Le flag est le nom du compte qui executera les commandes si on lance ce fichier.
Y a-t-il un intéret pour nous ?
