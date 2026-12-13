"""WSGI entry point for cPanel (Phusion Passenger) / Gunicorn / uWSGI.

In cPanel -> Setup Python App:
  Application startup file:  passenger_wsgi.py
  Application Entry point:   application
"""
import os
import sys

APP_DIR = os.path.dirname(os.path.abspath(__file__))
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

import bottle
import routes  # noqa: F401  (mounts all routes + /docs on bottle's default app)

application = bottle.default_app()
