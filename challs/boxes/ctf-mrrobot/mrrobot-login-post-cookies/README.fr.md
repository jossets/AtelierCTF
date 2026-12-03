Refaisons un GET sur la page de login, mais cette fois en sauvant les cookies.
````
curl -c cookies.txt http://mrrobot/wp-login.php
cat cookies.txt
````
curl sauve les cookies avec le flag -c <fichier>
curl envoie les cookies contenus dans un fichier avec -b <fichier>
Utiliser -b et -c permet de garder les cookies de session entre deux appels de curl.
````
curl -b cookies.txt -c cookies.txt -d param1=val -d param2=val -d rememberme=false -d wp-submit=Log+In -d redirect_to=http://mrrobot/wp-admin -d testcookie=1 http://mrrobot/wp-login.php
````
Regardons la réponse...
````
...
ERROR: XXXXX username. 
...
````

Le flag est la valeur de XXXX.
