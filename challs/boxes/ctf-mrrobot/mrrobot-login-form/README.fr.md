Faites un curl pour récupérer le code source de la page qui permet de se logguer.
````
curl http://mrrobot/wp-login > login.html
````
Extrayez le code qui est compris entre les balises <form> et </form> avec 'sed'

````
sed -n '/TAG2/,/TAG2/p' fichieraanalyser
sed -n '/<form/,/<\/form>/p' login.html
````
Identifiez l'url de destination avec action, la méthode avec method.
Identifiez les paramètres avec les 'name' des &ltinput

Le flag est le nom du champ qui contient le login.
