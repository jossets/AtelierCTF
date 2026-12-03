Recopier sur la kali le contenu du fichier xx.raw-md5
Demander à john de casser ce hash MD5 avec la liste rockyou.
````
john --wordlist=/usr/share/wordlists/rockyou.txt --format=Raw-MD5  hash.txt 

````

Le flag est le mot de passe.
