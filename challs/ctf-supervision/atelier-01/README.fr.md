Télécharger et décompresser le fichier en lien.
Installer Docker, et Docker-compose 
Lancer l'atelier 
```
unzip atelier.zip
cd atelier
# Sur les vieux dockers
docker-compose down && docker-compose rm -f && docker-compose build && docker-compose up
# Sur les docker récents
docker compose down && docker compose rm -f && docker compose build && docker compose up
```
