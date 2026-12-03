# Cible de l'atelier ctf-metasploit : services émulés en Python (FTP vsftpd 2.3.4, SSH, HTTP, IRC UnrealIRCd)
# + MariaDB réel. Un superviseur root ouvre les ports canoniques puis lance chaque service sous un UID dédié.
# Construction : docker build -t ctf-metasploit-lab:0.2.0 build/
FROM python:3.12-slim-bookworm

LABEL org.opencontainers.image.title="AtelierCTF ctf-metasploit-lab" \
      org.opencontainers.image.version="0.2.0"

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 LANG=C.UTF-8

RUN apt-get update \
 && apt-get install -y --no-install-recommends tini mariadb-server mariadb-client procps \
 && rm -rf /var/lib/apt/lists/*

# Protocole SSH de l'émulateur (échange de clés exigé par auxiliary/scanner/ssh/ssh_version).
RUN pip install --no-cache-dir --disable-pip-version-check paramiko==3.5.1

# Un UID par service (le paquet Debian a déjà créé « mysql », et l'image de base contient « irc ») :
# ftp 2000, irc 2001, www 2004, mysql 2005, ssh 2006. ftp et irc ont un shell (portes dérobées), les autres non.
RUN set -eu; \
    for spec in ftp:2000:/bin/sh irc:2001:/bin/sh www:2004:/usr/sbin/nologin \
                mysql:2005:/usr/sbin/nologin ssh:2006:/usr/sbin/nologin; do \
      name=${spec%%:*}; rest=${spec#*:}; uid=${rest%%:*}; sh=${rest#*:}; \
      if getent group "$name" >/dev/null; then groupmod -g "$uid" "$name"; else groupadd -g "$uid" "$name"; fi; \
      if id "$name" >/dev/null 2>&1; then usermod -u "$uid" -g "$uid" -d "/home/$name" -s "$sh" "$name"; \
      else useradd -u "$uid" -g "$uid" -d "/home/$name" -s "$sh" "$name"; fi; \
      install -d -o "$name" -g "$name" -m 0700 "/home/$name"; \
    done; \
    install -d -o ftp -g ftp -m 0755 /srv/ftp /opt/ftp-seed; \
    install -d -o www -g www -m 0755 /var/www/html/hidden /opt/http-seed; \
    install -d -o mysql -g mysql -m 0755 /run/mysqld; \
    install -d -o root -g root -m 0755 /var/lib/mysql-files; \
    # /var/lib/mysql est un tmpfs à l'exécution (read_only). La base est construite dans un modèle en lecture
    # seule que le superviseur recopie dans le datadir éphémère au démarrage.
    rm -rf /var/lib/mysql && install -d -o mysql -g mysql -m 0700 /var/lib/mysql /opt/mysql-seed

# Base initialisée à la construction : démarrage rapide, rien à créer au lancement de l'instance.
COPY --chown=root:root mysql/99-atelier.cnf /etc/mysql/mariadb.conf.d/99-atelier.cnf
COPY --chown=root:root mysql/init.sql /opt/mysql/init.sql
RUN set -eu; \
    mariadb-install-db --user=mysql --datadir=/opt/mysql-seed --skip-test-db \
        --auth-root-authentication-method=socket >/dev/null; \
    runuser -u mysql -- /usr/sbin/mariadbd --datadir=/opt/mysql-seed --skip-networking & \
    for i in $(seq 60); do mariadb-admin --protocol=socket ping >/dev/null 2>&1 && break; sleep 1; done; \
    mariadb < /opt/mysql/init.sql; \
    mariadb-admin shutdown; wait; \
    chmod -R go-rwx /opt/mysql-seed

COPY --chown=ftp:ftp ftp-seed/ /opt/ftp-seed/
COPY --chown=www:www http-seed/ /opt/http-seed/
COPY --chown=root:root services/ /opt/services/
COPY --chown=root:root web/ /var/www/html/
COPY --chown=root:root supervisor.py /opt/supervisor.py
# Aucun binaire setuid/setgid (mariadb-install-db en pose un sur l'outil PAM, inutile ici) : un shell obtenu sous
# l'UID d'un service n'a aucun moyen d'en changer. La construction échoue s'il en reste un.
RUN set -eu; \
    chmod -R a=rX,u+w /opt/services /var/www/html; chmod 0700 /opt/supervisor.py /opt/mysql; \
    rm -rf /usr/lib/mysql/plugin/auth_pam_tool_dir /usr/lib/mysql/plugin/auth_pam*.so; \
    find / -xdev -perm /6000 -type f -exec chmod ug-s {} + ; \
    test -z "$(find / -xdev -perm /6000 -type f)"

EXPOSE 21 22 80 3306 6200 6667
STOPSIGNAL SIGTERM
ENTRYPOINT ["/usr/bin/tini", "--", "python3", "/opt/supervisor.py"]
