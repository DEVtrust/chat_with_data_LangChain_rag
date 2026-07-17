"""
ASGI configuration for the django_rag project.

Exposes the ASGI callable as a module-level variable named ``application``.
Used by ASGI servers such as Uvicorn or Daphne for async request handling.

Reference:
    https://docs.djangoproject.com/en/5.1/howto/deployment/asgi/
"""
import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

application = get_asgi_application()
