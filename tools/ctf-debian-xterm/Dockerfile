#FROM tool-xterm:latest
#FROM debian:buster

FROM ubuntu:22.04



USER root

# apt
RUN apt-get update && \
    DEBIAN_FRONTEND=noninteractive  apt-get install -y net-tools netcat john nmap vim hydra zip telnet ftp steghide traceroute mariadb-client exiftool nano tshark curl gnupg wget

# ttyd
RUN wget https://github.com/tsl0922/ttyd/releases/download/1.7.3/ttyd.i686 -O /usr/bin/ttyd && \
    chmod a+x  /usr/bin/ttyd

# Metasploit Framework (challs/ctf-metasploit) : dépôt officiel Rapid7, installé une fois à la construction de
# l'image (réseau nécessaire seulement ici, jamais à l'exécution : le réseau de l'étudiant peut être isolé).
RUN curl -s https://raw.githubusercontent.com/rapid7/metasploit-omnibus/master/config/templates/metasploit-framework-wrappers/msfupdate.erb > /tmp/msfinstall && \
    chmod 755 /tmp/msfinstall && \
    /tmp/msfinstall && \
    rm -f /tmp/msfinstall

# sqlmap
COPY sqlmap-1.4.12.zip /tmp
RUN unzip /tmp/sqlmap-1.4.12.zip -d /opt && mv /opt/sqlmap-1.4.12 /opt/sqlmap && \
    rm /tmp/sqlmap*.zip

# User yolo
RUN useradd -ms /bin/bash  -u 3022 yolo &&\
    echo 'export SQLMAP_HOME=/opt/sqlmap'>> /home/yolo/.bashrc &&\
    echo 'export PATH=$PATH:$SQLMAP_HOME'>> /home/yolo/.bashrc &&\
    echo 'unset $(env |grep  npm_ | cut -d"=" -f1)' >> /home/yolo/.bashrc &&\
    echo 'alias sqlmap=sqlmap.py'>> /home/yolo/.bashrc 


# Wordlists
COPY rockyou.txt /usr/share/wordlists/rockyou.txt
RUN chmod 444 /usr/share/wordlists/rockyou.txt

# gobuster
COPY gobuster.zip /tmp 
RUN unzip /tmp/gobuster.zip -d /opt &&\
    chmod a+x  /opt/gobuster &&\
    echo 'export PATH=$PATH:/opt/'>> /home/yolo/.bashrc &&\
    rm /tmp/gobuster.zip

# dirb
COPY dirb.zip /tmp
RUN unzip /tmp/dirb.zip -d /opt &&\
    chmod a+x  /opt/dirb &&\
    rm /tmp/dirb.zip


COPY directory-list-2.3-medium.txt /usr/share/wordlists/dirbuster/
COPY directory-list-2.3-small.txt /usr/share/wordlists/dirbuster/
COPY common.txt /usr/share/wordlists/dirb/
COPY common.txt /usr/share/dirb/wordlists/
COPY common.txt /usr/share/wordlists/dirbuster/


COPY --chown=yolo:yolo bashrc /home/yolo/.bashrc
RUN chmod 644 /home/yolo/.bashrc

USER yolo
COPY --chown=yolo:yolo challenges /home/yolo/challenges

WORKDIR /home/yolo
CMD ["ttyd", "-p", "80", "-t", "disableLeaveAlert=true", "/bin/bash"]