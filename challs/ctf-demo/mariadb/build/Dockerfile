#
#  
#
FROM yoloctf/ctf-php-nginx-maria:latest

# Copy web site
COPY --chown=nobody www_site/ /var/www/html/

# Copy database dump
COPY --chown=nobody export.sql /dump.sql



