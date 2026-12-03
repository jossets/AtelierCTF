FROM yoloctf/ctf-ubuntu-sshd:latest

## Add user and his flag
RUN useradd -m -d /home/admin -s /bin/bash  admin &&\
    echo 'admin:adminpassword' | chpasswd 

COPY --chown=admin flag.txt /home/admin/flag.txt
