FROM debian:stable

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && \
    apt-get install -y tcpdump && \
    apt-get clean

# Fichiers de log 
RUN mkdir -p /pcap


# Scripts d'attaque
COPY sniffer.sh /usr/local/bin/sniffer.sh
RUN chmod +x /usr/local/bin/sniffer.sh

CMD ["/usr/local/bin/sniffer.sh"]
