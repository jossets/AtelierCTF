Maintenant que vous êtes root, regardez /etc/passwd
Copiez la ligne de Flag4 dans votre kali: echo 'xxxxx'>hash3.txt
Lancez john dessus
```
john hash3.txt
```
Le flag est le mot de passe du compte Flag4.

Le hash est au format $6$somesalt$someveryverylongencryptedpasswd
$6 : SHA-512
$somesalt : Un salt, pour compliquer le pré-calcul des hash
$xxxx     : Le hash
