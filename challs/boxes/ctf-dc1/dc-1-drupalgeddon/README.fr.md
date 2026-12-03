Drupal a souffert d'une faille majeure appelée Drupalgeddon. 
Elle a été patché, mais le patch a introduit une seconde faille...
Qui a aussitot été patché, mais le patch a introduit une troisième faille...
Vous allez exploiter la CVE 2014-3704 qui est référencée sur exploit-db:
https://www.exploit-db.com/exploits/34992
Lisez les explications.

Cette faille est une injection sql, grâce à laquelle nous allons créer un nouvel utilisateur avec des droits d'administration de Drupal.
Cherchez la variable 'post_data'. C'est la charge utile qui contient les commandes SQL.
On pourrait l'utiliser pour lister le contenu de la table... ouvrir un shell... Certains exploits de Drupalgeddon le font.

Cette injection SQL va insérer des entrées dans 2 tables. La table users, et une seconde table. Le flag est le nom de cette seconde table.

Pour copier le code de l'exploit: sur exploit-db, cliquez sur {} (view raw), et faite un copier-coller dans un fichier sous kali.
Un petit chmod, et utilisez cet exploit pour vous créer un compte admin personnel:
$ ./34992.py -t http://192.168.1.14 -u USERACREER -p PASSWORDDUUSERACREER
