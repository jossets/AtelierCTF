Jetons un oeil à cryptpass.py.
Le message est encodé en base64, subit un décalage de lettres de type Rot13, puisest inversé.
Inversons ce traitement en shell.
````
echo "BASE64" | rev | tr '[A-Za-z]' '[N-ZA-Mn-za-m]' | base64 -d
````

Le flag est cryptedpass.txt décodé.
