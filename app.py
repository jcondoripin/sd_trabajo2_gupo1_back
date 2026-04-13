import os
import uuid
from PIL import Image, UnidentifiedImageError
from flask import Flask, request, jsonify, send_from_directory
from flask_login import LoginManager, UserMixin, login_user, current_user, login_required, logout_user
from flask_cors import CORS
from werkzeug.utils import secure_filename
from dotenv import load_dotenv

load_dotenv()

def get_env(name, default=None, required=False):
    value = os.getenv(name, default)
    if required and value is None:
        raise RuntimeError(f"Falta la variable de entorno: {name}")
    return value

app = Flask(__name__)

app.secret_key = get_env("SECRET_KEY", required=True)

cors_origin = get_env("CORS_ORIGIN", "http://localhost:5173")

app.config.update(
    SESSION_COOKIE_SECURE=True,
    SESSION_COOKIE_SAMESITE='None',
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_PATH='/',
    SESSION_COOKIE_DOMAIN=None,
    REMEMBER_COOKIE_SECURE=True,
    REMEMBER_COOKIE_SAMESITE='None'
)

CORS(
    app,
    resources={r"/api/*": {"origins": cors_origin}},
    supports_credentials=True,
    methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"]
)

max_content_length = int(get_env("MAX_CONTENT_LENGTH", 5 * 1024 * 1024))
max_file_size = int(get_env("MAX_FILE_SIZE", 5 * 1024 * 1024))
upload_path = get_env("UPLOAD_PATH", "uploads")
upload_extensions = get_env("UPLOAD_EXTENSIONS", ".jpg,.jpeg,.png,.gif")

app.config["MAX_CONTENT_LENGTH"] = max_content_length
app.config["UPLOAD_EXTENSIONS"] = {ext.strip().lower() for ext in upload_extensions.split(",")}
app.config["UPLOAD_PATH"] = upload_path
app.config["MAX_FILE_SIZE"] = max_file_size

Image.MAX_IMAGE_PIXELS = int(get_env("MAX_IMAGE_PIXELS", 50_000_000))
os.makedirs(app.config["UPLOAD_PATH"], exist_ok=True)

login_manager = LoginManager(app)

class User(UserMixin):
    def __init__(self, id):
        self.id = id

    def get_id(self):
        return str(self.id)

@login_manager.user_loader
def load_user(user_id):
    return User(user_id)

USERS_DB = {
    1: {"username": "user1", "password": "pass1"},
    2: {"username": "user2", "password": "pass2"}
}

def allowed_image_extension(filename: str) -> bool:
    ext = os.path.splitext(filename)[1].lower()
    return ext in app.config["UPLOAD_EXTENSIONS"]

def validate_image(file_stream, original_filename: str) -> bool:
    try:
        file_stream.seek(0)
        with Image.open(file_stream) as img:
            img.verify()

        file_stream.seek(0)
        with Image.open(file_stream) as img:
            real_format = img.format

        ext = os.path.splitext(original_filename)[1].lower()
        format_map = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".gif": "GIF"}
        expected_format = format_map.get(ext)

        if expected_format and real_format != expected_format:
            return False

        file_stream.seek(0)
        return True
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        return False

@app.errorhandler(413)
def too_large(e):
    return jsonify({"error": "El archivo es demasiado grande. El límite es 5 MB."}), 413

@app.errorhandler(401)
def unauthorized(e):
    return jsonify({"error": "No autenticado"}), 401

@app.route("/api/login", methods=["POST"])
def api_login():
    data = request.get_json(silent=True) or {}
    username = data.get("username")
    password = data.get("password")

    user_id = None
    for uid, info in USERS_DB.items():
        if info["username"] == username and info["password"] == password:
            user_id = uid
            break

    if user_id is None:
        return jsonify({"error": "Credenciales inválidas"}), 401

    user = User(user_id)
    login_user(user)

    return jsonify({
        "message": "Inicio de sesión exitoso",
        "user_id": user_id,
        "username": username
    }), 200

@app.route("/api/logout", methods=["POST"])
@login_required
def api_logout():
    logout_user()
    return jsonify({"message": "Sesión cerrada exitosamente"}), 200

@app.route("/api/me", methods=["GET"])
@login_required
def api_me():
    user_id = int(current_user.id)
    return jsonify({
        "user_id": user_id,
        "username": USERS_DB[user_id]["username"]
    }), 200

@app.route("/api/files", methods=["GET"])
@login_required
def api_get_files():
    user_dir = os.path.join(app.config["UPLOAD_PATH"], str(current_user.id))
    files = os.listdir(user_dir) if os.path.exists(user_dir) else []
    return jsonify({"files": files}), 200

@app.route("/api/upload", methods=["POST"])
@login_required
def api_upload():
    if "file" not in request.files:
        return jsonify({"error": "No se envió ningún archivo"}), 400

    uploaded_file = request.files["file"]
    filename = secure_filename(uploaded_file.filename)

    if filename == "":
        return jsonify({"error": "Nombre de archivo vacío"}), 400

    if not allowed_image_extension(filename):
        return jsonify({"error": "Tipo de archivo no permitido. Solo JPG, PNG y GIF."}), 400

    if request.content_length and request.content_length > app.config["MAX_FILE_SIZE"]:
        return jsonify({"error": "El archivo excede el límite de tamaño permitido."}), 413

    if not validate_image(uploaded_file.stream, filename):
        return jsonify({"error": "El archivo no es una imagen válida o su formato no coincide con la extensión."}), 400

    user_dir = os.path.join(app.config["UPLOAD_PATH"], str(current_user.id))
    os.makedirs(user_dir, exist_ok=True)

    file_ext = os.path.splitext(filename)[1]
    unique_filename = f"{uuid.uuid4().hex}{file_ext}"

    try:
        uploaded_file.save(os.path.join(user_dir, unique_filename))
    except Exception:
        return jsonify({"error": "Error al guardar el archivo"}), 500

    return jsonify({
        "message": "Archivo subido correctamente",
        "filename": unique_filename
    }), 201

@app.route("/api/uploads/<filename>")
@login_required
def api_serve_file(filename):
    user_dir = os.path.join(app.config["UPLOAD_PATH"], str(current_user.id))
    return send_from_directory(user_dir, filename)

@app.route("/login/<int:user_id>")
def login_test(user_id):
    if user_id in USERS_DB:
        login_user(User(user_id))
        return jsonify({"message": f"Logged in as user {user_id} (para pruebas rápidas)"}), 200
    return jsonify({"error": "Usuario no existe"}), 404

@app.route("/")
def home():
    return jsonify({"message": "API de gestión de imágenes funcionando. Conéctate desde React en /api/"})

if __name__ == "__main__":
    host = get_env("FLASK_HOST", "localhost")
    port = int(get_env("FLASK_PORT", 4321))
    debug = get_env("FLASK_DEBUG", "true").lower() == "true"

    app.run(host=host, port=port, debug=debug)