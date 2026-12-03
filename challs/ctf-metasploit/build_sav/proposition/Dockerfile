FROM python:3.12-slim

LABEL org.opencontainers.image.title="ESNA Metasploit CTF target"
LABEL org.opencontainers.image.description="Isolated training target with protocol emulators"
LABEL org.opencontainers.image.version="0.1.0"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# util-linux provides runuser; tini handles PID 1 and signal forwarding.
RUN apt-get update && apt-get install -y --no-install-recommends \
      util-linux tini \
    && rm -rf /var/lib/apt/lists/*

# Dedicated unprivileged identities. Services listen on high ports so they
# do not need CAP_NET_BIND_SERVICE or root privileges.
RUN useradd --uid 2000 --create-home --shell /usr/sbin/nologin ftp \
 && useradd --uid 2001 --create-home --shell /usr/sbin/nologin irc \
 && useradd --uid 2002 --create-home --shell /usr/sbin/nologin distcc \
 && useradd --uid 2003 --create-home --shell /usr/sbin/nologin samba \
 && useradd --uid 2004 --create-home --shell /usr/sbin/nologin www \
 && useradd --uid 2005 --create-home --shell /usr/sbin/nologin mysql \
 && useradd --uid 2006 --create-home --shell /usr/sbin/nologin ssh \
 && useradd --uid 2007 --create-home --shell /usr/sbin/nologin ctf

RUN mkdir -p /opt/services/{ftp,irc,distcc,smb,http,mysql,ssh} \
             /opt/ctf/flags /var/www/html

COPY services/ /opt/services/
COPY web/ /var/www/html/
COPY entrypoint.sh /entrypoint.sh

RUN chown -R ftp:ftp /opt/services/ftp \
 && chown -R irc:irc /opt/services/irc \
 && chown -R distcc:distcc /opt/services/distcc \
 && chown -R samba:samba /opt/services/smb \
 && chown -R www:www /opt/services/http /var/www/html \
 && chown -R mysql:mysql /opt/services/mysql \
 && chown -R ssh:ssh /opt/services/ssh \
 && chown root:root /opt/ctf /entrypoint.sh \
 && chmod 0755 /entrypoint.sh \
 && chmod -R a=rX /opt/services /var/www/html \
 && chmod 0750 /opt/ctf/flags

EXPOSE 2121 6667 3632 445 139 8080 3306 2222

ENTRYPOINT ["/usr/bin/tini", "--", "/entrypoint.sh"]
