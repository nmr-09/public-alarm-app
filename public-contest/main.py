"""Compatibility entry point for local runs and WSGI servers."""

from alarm_app.main import app


if __name__ == '__main__':
    app.run(host='127.0.0.1', port=5000, load_dotenv=False)
