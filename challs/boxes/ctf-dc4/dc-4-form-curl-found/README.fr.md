````
curl -v -X XXMETHOD -F "XXPARAM1=admin" -F "XXPARAM2=megapassword"  http://dc-4/XXURL
````
Envoyer le formulaire avec curl.
Le header de la réponse est différent de celui vu avec le navigateur.
Ce n'est pas 200 OK, mais un XXX Found
````
< HTTP/1.1 XXX Continue
< HTTP/1.1 XXX Found
````
Le flag est le code qui correspond à Found.
