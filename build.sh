#!/usr/bin/env bash
# Runs on the server every time you deploy (Render "Build Command": bash build.sh)
set -o errexit
pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate --no-input

# Create the first admin account (free Render plans have no Shell).
# Set DJANGO_SUPERUSER_USERNAME, DJANGO_SUPERUSER_EMAIL and DJANGO_SUPERUSER_PASSWORD in Render's
# Environment settings. If that account already exists, nothing changes. Remove the password setting afterwards.
if [ -n "$DJANGO_SUPERUSER_USERNAME" ] && [ -n "$DJANGO_SUPERUSER_PASSWORD" ]; then
  python manage.py createsuperuser --no-input 2>/dev/null && echo "Admin account created." || echo "Admin account already exists, nothing changed."
fi
