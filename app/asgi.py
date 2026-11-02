import os

from app.core.config import load_settings
from app.main import create_app

app = create_app(load_settings(os.environ))
