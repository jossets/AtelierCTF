  Une fois loggués vous avez accés à un outil qui vous donne des infos sur le serveur.
  Ca sens l'injection de commande à plein nez...
  Regardez le code source de la page web. Le code est très propre. C'est rarement le cas.

  ````
  <form method="post" action="command.php">
	<strong>Run Command:</strong><br>
	<input type="radio" name="XXX" value="ls -l" checked="checked">List Files<br />
	<input type="radio" name="XXX" value="du -h">Disk Usage<br />
	<input type="radio" name="XXX" value="df -h">Disk Free<br />
	<p>
	<input type="submit" name="submit" value="Run">
  </form>
  ````
  Le formulaire va renvoyer un paramètre qui contient une commande shell.
  Ouvrez les outils de développeur, lancez une commande et regardez dans l'onglet réseau comment le POST est envoyé.

  Le flag est le nom du paramètre contenant la comande shell.
