Lancer le binaire avec l'argument pour afficher l'aide.
Ce binaire est une variante du programme tee qui permet de diriger stdin sur stdout ET vers un fichier.
````
echo "Salut le monde" > monfichier.txt
cat monfichier.txt
echo "Yolo" | tee monfichier.txt  
cat monfichier.txt
````
Vous notez que vous venez d'ECRASER le fichier.

Le flag est l'argument sous forme -x qui permet d'ajouter une ligne à la fin d'un fichier SANS l'écraser.
