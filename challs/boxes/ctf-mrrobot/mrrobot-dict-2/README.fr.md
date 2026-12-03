Regardez la taille du fichier .dic (ls -al), le nombre de lignes (wc).
Triez le fichier (sort)
Comptez les duplicats (uniq -c)
````
ls -al xx.dic
cat xx.dic | wc
cat xx.dic | sort
cat xx.dic | sort | uniq -c
````
Ce dictionnaire a visiblement été généré en concaténant n fois le même fichier.
Supprimons les doublons (uniq).
````
cat xx.dic | sort | uniq > dictionnaire.txt
````

Le flag est la valeur de n.
