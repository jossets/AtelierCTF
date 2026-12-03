-- Base de démonstration de la cible ctf-metasploit-lab (exécutée à la construction de l'image).
-- Le flag de la table `secrets` est inséré au démarrage par le superviseur (jamais présent dans l'image).

-- root : connexion locale par socket Unix seulement (superviseur) ; aucun compte anonyme.
DELETE FROM mysql.global_priv WHERE User = '';
DELETE FROM mysql.proxies_priv WHERE Host NOT IN ('localhost', '');  -- nom d'hôte de la construction
DROP DATABASE IF EXISTS test;

CREATE DATABASE boutique CHARACTER SET utf8mb4;
USE boutique;

CREATE TABLE clients (
  id INT AUTO_INCREMENT PRIMARY KEY,
  nom VARCHAR(64) NOT NULL,
  ville VARCHAR(64) NOT NULL,
  email VARCHAR(128) NOT NULL
);
INSERT INTO clients (nom, ville, email) VALUES
  ('Martin', 'Paris', 'c.martin@example.org'),
  ('Bernard', 'Lyon', 'n.bernard@example.org'),
  ('Dubois', 'Lille', 'a.dubois@example.org'),
  ('Thomas', 'Nantes', 'j.thomas@example.org');

CREATE TABLE commandes (
  id INT AUTO_INCREMENT PRIMARY KEY,
  client_id INT NOT NULL,
  produit VARCHAR(64) NOT NULL,
  montant DECIMAL(8,2) NOT NULL
);
INSERT INTO commandes (client_id, produit, montant) VALUES
  (1, 'Routeur', 89.90), (2, 'Switch 24 ports', 149.00), (3, 'Câble RJ45 5 m', 7.50), (1, 'Point d''accès', 119.00);

CREATE TABLE secrets (
  nom VARCHAR(64) PRIMARY KEY,
  valeur VARCHAR(255) NOT NULL
);

-- Compte faible visé par auxiliary/scanner/mysql/mysql_login : lecture seule, sans privilège FILE.
CREATE USER 'admin'@'%' IDENTIFIED BY 'password';
GRANT SELECT, SHOW DATABASES ON *.* TO 'admin'@'%';
FLUSH PRIVILEGES;
