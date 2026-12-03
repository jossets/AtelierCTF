Cherchons les fichiers avec unsticky bit:
````
find / -perm -4000 2>/dev/null | xargs ls -al
````

Le flag est le fichier avec sticky bit qui va nous permettre de passer root.
