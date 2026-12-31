import importlib

# The filename contains a space, so a normal import statement cannot load it.
typing_app = importlib.import_module("typing test")

# Gunicorn does not run __main__ blocks, so create the database tables here.
# init_db() is safe to call more than once.
typing_app.init_db()

app = typing_app.app
