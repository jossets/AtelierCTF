Copie le hash de Fxx dans un fichier, et demande à john de le casser
```
echo '$S$DWGrxefxxxxxxxxxxxxxxxxxxxxxxxxxxxx3QBwC0EkvBQ/9TCGg'>hash1.txt
john hash1.txt
```
Le flag est le mot de passe.

Le hash est au format $S$someveryverylongencryptedpasswd
Le $S précise le format Drupal7 [SHA512 256/256 AVX2 4x]
