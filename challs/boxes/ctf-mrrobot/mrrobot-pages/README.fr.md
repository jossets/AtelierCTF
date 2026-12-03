Utilisez wpscan pour récupérer des informations sur wordpress.
````
wpscan --url http://mrrobot --enumerate p
wpscan --url http://mrrobot --enumerate u
````
wpscan permet de lister les pages (--enumerate p), et extraire les users (--enumerate u) qui apparaissent comme auteurs des posts.
Ici, rien... bizarre.
Le format de wordpress est simple. Pour affiche la page numéro 1:
````
curl http://mrrobot/wordpress/?page_id=1
````
Vous allez être redirigé vers une url au format 
````
wordpress/annee/mois/jour/titre/
````

Le flag est l'url au format annee/mois/jour/titre de la page 4.
