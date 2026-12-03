````
curl -v -X XXMETHOD -F "XXPARAM1=admin" -F "XXPARAM2=megapassword"  http://dc-4/XXURL
````
Une réponse HTTP Found permet de faire une redirection.
L'entête location précise l'url vers laquelle nous sommes redirigés.
Cette redirection a été suivie de façon transparente par le navigateur.  
````
< Location: xxxxx.php
````
Le flag est la page vers laquelle nous sommes redirigés.
