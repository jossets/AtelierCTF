Dans le terminal, faire 
```
curl -v http:dc-4
```
```
-v demande à curl de nous dumper les informations suivantes:
* : commentaires
> : Header du message envoyé
< : Header de la réponse
xx: Contenu de la réponse
```
Le Flag est la valeur du champ 'Transfer-Encoding' du Header HTTP de la réponse.
