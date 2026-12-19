#!/usr/bin/env bash
# Runs on the server every time you deploy (Render "Build Command": ./build.sh)
set -o errexit
pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate --no-input
