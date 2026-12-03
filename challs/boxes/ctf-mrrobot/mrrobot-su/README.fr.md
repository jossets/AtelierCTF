Le service ssh n'est pas ouvert, nous allons utiliser su.
````
su robot
su: must be run from a terminal
````
Le shell que nous avons utilisé est basique, et ne se comporte pas comme un terminal.
Utilisons python pour nous créer un terminal:
````
python -c 'import pty; pty.spawn("/bin/bash")'
su robot
````

Le flag est la clef 2-3.
