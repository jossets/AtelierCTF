FROM yoloctf/ctf-alpine-python3-server:latest


# Server bind to tcp port PORT
# and map socket to /app/app.py stdin/stdout

ENV PORT=4000
COPY --chown=ctf app.py flag.txt /app/
