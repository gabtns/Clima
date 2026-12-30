#!/usr/bin/env bash
# Arranca la web y, al lado, el lector de avisos del SMN.
set -e
python manage.py migrate --noinput
( while true; do python manage.py leer_avisos --continuo || true; sleep 5; done ) &
# Un solo proceso: comparte lo guardado en memoria entre todas las visitas.
exec gunicorn config.wsgi --workers 1 --threads 8 --timeout 60 --bind "0.0.0.0:${PORT:-8000}"
