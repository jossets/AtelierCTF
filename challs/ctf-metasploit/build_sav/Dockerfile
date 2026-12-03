# Cible du challenge ctf-metasploit-vsftpd-234 : émulation de la porte dérobée vsftpd 2.3.4 (CVE-2011-2523),
# voir vsftpd_234_emu.py pour ce qui est reproduit (et pourquoi ce n'est pas le vrai binaire d'origine).
FROM python:3.12-slim

RUN useradd --uid 2000 --create-home --shell /bin/sh ftp

COPY --chown=root:root vsftpd_234_emu.py /opt/vsftpd_234_emu.py
COPY --chown=root:root entrypoint.sh /entrypoint.sh
RUN chmod 755 /entrypoint.sh /opt/vsftpd_234_emu.py

EXPOSE 21 6200
ENTRYPOINT ["/entrypoint.sh"]
