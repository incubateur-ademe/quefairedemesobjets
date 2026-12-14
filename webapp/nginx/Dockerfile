# This is ran from the repo's root
# in the docker compose so paths reflect this behaviour.
# servers.conf.erb is at the repo's root: the gateway (nginx/nginx.Dockerfile)
# renders it too.
FROM nginx:1.31.9-alpine
RUN apk add --no-cache ruby
COPY webapp/nginx/nginx.conf /etc/nginx/nginx.conf
COPY webapp/nginx/entrypoint.sh /entrypoint.sh
COPY servers.conf.erb /etc/nginx/servers.conf.erb
RUN chmod +x /entrypoint.sh
ENTRYPOINT ["/entrypoint.sh"]
