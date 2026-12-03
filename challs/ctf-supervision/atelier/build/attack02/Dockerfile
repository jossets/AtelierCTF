FROM debian:stable

RUN apt-get update && \
    apt-get install -y curl wget && \
    apt-get clean

COPY trafficgen.sh /usr/local/bin/trafficgen.sh
RUN chmod +x /usr/local/bin/trafficgen.sh

CMD ["/usr/local/bin/trafficgen.sh"]
