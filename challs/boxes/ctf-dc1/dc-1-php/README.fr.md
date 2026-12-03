Il existe de nombreuses façon d'obtenir un shell avec un compte administrateur sur Drupal.
Vous avez accès à de nombreux outils d'administration, ça va être facile.

Vérifiez que vous pouvez utiliser du code php dans les articles.
Dans l'onglet [Modules], vérifiez que 'PHP filter' est coché. Si ce n'est pas le cas, cochez et Sauvez.
Sur la ligne 'PHP Filter', cliquez sur Permission, et vérifiez que sur la ligne 'Use the PHP code text format', 'Administrator' est coché. Si ce n'est pas le cas, cochez et Sauvez.

Vous pouvez publier des articles comportant du code PHP...
Dans le menu en haut [Add content], choisissez [Article].
Donnez lui un titre.
Selectionnez 'Text format'-'PHP Code'.
Et entrez votre code PHP dans le texte.
<?php system('id') ?>
Cliquez sur [Preview] pour executer votre code.

Le flag est le nom du compte linux qui execute votre code php. 

Ne cliquez pas sur [Save], cliquez sur [Preview]. Les articles sont publiés sur la page d'accueil de Drupal... et tout le monde va éxécuter votre script en boucle. Vous risquez de pourrir le serveur, qui va freezer, voire faire cadeau de votre code à vos collègues...
C'est une habitude saine à prendre sur les serveurs publics, évitez d'injecter votre webshell dans la page d'accueil, sinon elle se déclenche pour tous les utilisateurs, scans... Et les utilisateurs quand ils sont énervés demandent le reboot du serveur. Vous n'aurez plus qu'à tout recommencer...
Là, vous allez pouvoir lancer plusieurs commandes shell à la suite, proprement, sans impacter personne.

Note: Si vous rencontrez un serveur sur lequel ce module n'est pas installé, vous pouvez l'uploader, ou uploader un module shell-7.x-1.0-beta5.zip...
