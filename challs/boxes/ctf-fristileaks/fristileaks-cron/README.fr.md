/tmp/runthis est executé chaque minute avec le compte de jerry.
Vous pouvez y entrer des commande shell, une par ligne
Les commandes doivent commencer par /home/admin ou /usr/bin
Il est interdit d'utiliser | & ou ;

Note: Pour identifier les taches de cron : `cat /etc/crontab`, `ls /etc/cron.*`
Ecrire votre commande dans /tmp/runthis et attendre que cron se déclenche
````
cd /home/admin/
ls -al
````

Le flag est le nom d'un fichier en lecture seule presque pour tout le monde.
