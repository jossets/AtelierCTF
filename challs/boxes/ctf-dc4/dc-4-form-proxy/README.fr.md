Ouvrez un proxy intercepteur sur votre Kali (Burp, mitmproxy...), et regardez le détail du POST.
Pour modifier le POST:
- Selectionnez le POST. Il s'affiche dans la partie droite.
- Cliquez sur l'icone [Stylo]
- Modifiez radio=df+-h&submit=Run en radio=uname+-a&submit=Run
- Les espaces sont remplacés par des +
- Validez votre modification avec l'icone [Check]
- Pressez Replay en haut à gauche.
- Dans la partie droite, regardez l'onglet [Response]
Le flag est la version du kernel sous la forme a.b.c-d-686.
Une recherche sur Internet permet de savoir que ce kernel a étét publié le 11 Dec 2016.
C'est vieux... Nous n'allons pas le faire, mais on pourait utiliser un exploit kernel pour passer root.
