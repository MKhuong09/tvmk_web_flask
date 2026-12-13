import os

from website import create_app

app = create_app()

if __name__ == '__main__':
    if os.getenv('APP_ENV', 'development').lower() == 'production':
        raise SystemExit("Run production deployments with Gunicorn, not Flask's development server.")
    app.run(debug=os.getenv('FLASK_DEBUG', 'false').lower() == 'true')