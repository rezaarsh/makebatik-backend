from flask import Flask, jsonify
from flask_cors import CORS
from werkzeug.exceptions import HTTPException
from config import Config
from routes.generator import generator_bp
from routes.health import health_bp
from routes.mockup import mockup_bp
from routes.similarity import similarity_bp
from routes.studio import studio_bp
from routes.auth import auth_bp

def create_app() -> Flask:
    app = Flask(__name__)
    # Beri sedikit ruang ekstra untuk header multipart di atas batas file 10 MB
    app.config['MAX_CONTENT_LENGTH'] = Config.MAX_UPLOAD_BYTES + (2 * 1024 * 1024)

    origins = '*' if Config.CORS_ORIGINS == ['*'] else Config.CORS_ORIGINS
    CORS(
        app,
        resources={r"/api/*": {"origins": Config.CORS_ORIGINS}},
        allow_headers=["Content-Type", "Authorization"],
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    )

    app.register_blueprint(health_bp, url_prefix='/api')
    app.register_blueprint(generator_bp, url_prefix='/api')
    app.register_blueprint(similarity_bp, url_prefix='/api')
    app.register_blueprint(mockup_bp, url_prefix='/api')
    app.register_blueprint(studio_bp, url_prefix='/api')
    app.register_blueprint(auth_bp)

    @app.errorhandler(413)
    def handle_too_large(_err):
        return jsonify(
            {'error': f'Ukuran upload melebihi batas maks. {Config.MAX_UPLOAD_MB} MB.'}
        ), 413

    @app.errorhandler(HTTPException)
    def handle_http_exception(err: HTTPException):
        return jsonify({'error': err.description}), err.code

    @app.errorhandler(Exception)
    def handle_unexpected(_err: Exception):
        return jsonify({'error': 'Terjadi kesalahan internal pada server.'}), 500

    return app


app = create_app()

if __name__ == '__main__':
    app.run(
        host='0.0.0.0',
        port=Config.PORT,
        debug=(Config.FLASK_ENV == 'development'),
    )