"""
Zenbot — 3-step image hatching tool for Dobot robot arm.
"""

from flask import Flask

from routes.web import web_bp
from routes.api_image import api_image_bp
from routes.api_robot import api_robot_bp


def create_app():
    app = Flask(__name__)
    app.secret_key = "zenbot-hatch-dev"

    app.register_blueprint(web_bp)
    app.register_blueprint(api_image_bp)
    app.register_blueprint(api_robot_bp)

    return app


if __name__ == "__main__":
    create_app().run(debug=True, port=5000)
