import os
import io
import uuid
 
from flask import Flask, render_template, request, redirect, url_for, flash, send_file, abort
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from flask_wtf.csrf import CSRFProtect
from functools import wraps
import qrcode
 
from models import db, User, Category, Station, StationImage
 
app = Flask(__name__)
 
basedir = os.path.abspath(os.path.dirname(__file__))
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'tajne-heslo-pro-vyvoj')
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(basedir, 'database.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
 
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
 
db.init_app(app)
CSRFProtect(app)
 
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'admin_login' 
 
os.makedirs(os.path.join(basedir, 'static', 'uploads'), exist_ok=True)
 
 
@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))
 
 
def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role not in ['admin', 'teacher']:
            abort(403)
        return f(*args, **kwargs)
    return decorated_function
 
 
def admin_only(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            abort(403)
        return f(*args, **kwargs)
    return decorated_function
 
 
def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS
 
 
def save_photos(station, files):
    skipped = 0
    for file in files:
        if not file or file.filename == '':
            continue
        if not allowed_file(file.filename):
            skipped += 1
            continue
        ext = file.filename.rsplit('.', 1)[1].lower()
        filename = f"{uuid.uuid4().hex}.{ext}"
        file.save(os.path.join(app.root_path, 'static', 'uploads', filename))
        db.session.add(StationImage(filename=filename, station_id=station.id))
    if skipped:
        flash('Některé soubory nebyly nahrány, povoleny jsou pouze obrázky.', 'error')
 
 
#--------------------------VISITOR

@app.route('/')
def index():
    categories = Category.query.all()
    stations_count = Station.query.filter_by(is_active=True).count()
    return render_template('visitor/home.html', categories=categories, stations_count=stations_count)
 
 
@app.route('/stations')
def station_list():
    category_id = request.args.get('category', type=int)
    query = Station.query.filter_by(is_active=True)
    if category_id:
        query = query.filter(Station.categories.any(Category.id == category_id))
    stations = query.order_by(Station.order).all()
    categories = Category.query.all()
    return render_template('visitor/station_list.html', stations=stations, categories=categories, selected_category=category_id)
 
 
@app.route('/station/<int:station_id>')
def station_detail(station_id):
    station = Station.query.get_or_404(station_id)
    if not station.is_active and not current_user.is_authenticated:
        abort(404)
    cat_ids = [cat.id for cat in station.categories]
    related = []
    if cat_ids:
        related = (
            Station.query
            .filter(
                Station.is_active == True,
                Station.id != station_id,
                Station.categories.any(Category.id.in_(cat_ids))
            )
            .limit(3)
            .all()
        )
    return render_template('visitor/station_detail.html', station=station, related=related)
 
 
@app.route('/qr/<qr_code>')
def qr_redirect(qr_code):
    station = Station.query.filter_by(qr_code=qr_code).first_or_404()
    return redirect(url_for('station_detail', station_id=station.id))
 
 
@app.route('/scan')
def scan():
    return render_template('visitor/scan.html')
 
 
#--------------------------AUTH--------------------------
 
@app.route('/admin_login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            login_user(user)
            return redirect(url_for('admin'))
        flash('Špatné přihlašovací údaje.', 'error')
    return render_template('admin/login.html')
 
 
@app.route('/admin_logout')
@login_required
def admin_logout():
    logout_user()
    return redirect(url_for('index'))
 
 
#---------------------------------ADMIN
 
@app.route('/admin')
@login_required
@admin_required
def admin():
    stations = Station.query.order_by(Station.order).all()
    return render_template('admin/dashboard.html', stations=stations)
 
 
@app.route('/admin/station/new', methods=['GET', 'POST'])
@login_required
@admin_required
def new_station():
    if request.method == 'POST':
        station = Station(
            name=request.form.get('name'),
            floor=request.form.get('floor', 0, type=int),
            room_number=request.form.get('room_number'),
            description=request.form.get('description'),
            equipment=request.form.get('equipment'),
            projects=request.form.get('projects'),
            contact_person=request.form.get('contact_person'),
            contact_email=request.form.get('contact_email'),
            qr_code=uuid.uuid4().hex[:12]
        )
        selected_ids = [int(i) for i in request.form.getlist('categories')]
        station.categories = Category.query.filter(Category.id.in_(selected_ids)).all()
 
        db.session.add(station)
        db.session.commit()
 
        save_photos(station, request.files.getlist('new_photos'))
        db.session.commit()
 
        flash('Stanoviště bylo vytvořeno!', 'success')
        return redirect(url_for('edit_station', station_id=station.id))
 
    all_categories = Category.query.all()
    return render_template('admin/new_station.html', all_categories=all_categories)
 
 
@app.route('/admin/station/edit/<int:station_id>', methods=['GET', 'POST'])
@login_required
@admin_required
def edit_station(station_id):
    station = Station.query.get_or_404(station_id)
 
    if request.method == 'POST':
        selected_ids = [int(i) for i in request.form.getlist('categories')]
        station.categories = Category.query.filter(Category.id.in_(selected_ids)).all()
 
        station.name = request.form.get('name')
        station.floor = request.form.get('floor', 0, type=int)
        station.room_number = request.form.get('room_number')
        station.description = request.form.get('description')
        station.equipment = request.form.get('equipment')
        station.projects = request.form.get('projects')
        station.contact_person = request.form.get('contact_person')
        station.contact_email = request.form.get('contact_email')
        station.is_active = 'is_active' in request.form
 
        for photo_id in request.form.getlist('delete_photos'):
            photo = StationImage.query.filter_by(id=int(photo_id), station_id=station.id).first()
            if photo:
                file_path = os.path.join(app.root_path, 'static', 'uploads', photo.filename)
                if os.path.exists(file_path):
                    os.remove(file_path)
                db.session.delete(photo)
 
        save_photos(station, request.files.getlist('new_photos'))
 
        db.session.commit()
        flash('Data updated!', 'success')
        return redirect(url_for('edit_station', station_id=station.id))
 
    all_categories = Category.query.all()
    station_category_ids = [c.id for c in station.categories]
    return render_template('admin/edit_station.html',
                           station=station,
                           all_categories=all_categories,
                           station_category_ids=station_category_ids)
 
 
@app.route('/admin/station/delete/<int:station_id>', methods=['POST'])
@login_required
@admin_only
def delete_station(station_id):
    station = Station.query.get_or_404(station_id)
    for img in station.images:
        file_path = os.path.join(app.root_path, 'static', 'uploads', img.filename)
        if os.path.exists(file_path):
            os.remove(file_path)
    db.session.delete(station)
    db.session.commit()
    flash('Stanoviště bylo smazáno.', 'success')
    return redirect(url_for('admin'))
 
 
@app.route('/admin/station/<int:station_id>/qr')
@login_required
@admin_required
def download_qr(station_id):
    station = Station.query.get_or_404(station_id)
    base_url = os.environ.get('BASE_URL', request.host_url.rstrip('/'))
    url = f"{base_url}/qr/{station.qr_code}"
 
    img = qrcode.make(url)
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    buf.seek(0)
    return send_file(buf, mimetype='image/png',
                     download_name=f"qr_{station.room_number}.png")
 
 
@app.route('/admin/categories')
@login_required
@admin_only
def categories():
    all_categories = Category.query.all()
    return render_template('admin/categories.html', categories=all_categories)
 
 
@app.route('/admin/categories/new', methods=['GET', 'POST'])
@login_required
@admin_only
def new_category():
    if request.method == 'POST':
        category = Category(
            name=request.form.get('name'),
            description=request.form.get('description'),
            icon=request.form.get('icon') or '📌',
            color=request.form.get('color') or '#3B82F6'
        )
        db.session.add(category)
        db.session.commit()
        flash('Kategorie byla vytvořena!', 'success')
        return redirect(url_for('categories'))
    return render_template('admin/new_category.html')
 
 
@app.route('/admin/categories/edit/<int:category_id>', methods=['GET', 'POST'])
@login_required
@admin_only
def edit_category(category_id):
    category = Category.query.get_or_404(category_id)
    if request.method == 'POST':
        category.name = request.form.get('name')
        category.description = request.form.get('description')
        category.icon = request.form.get('icon')
        category.color = request.form.get('color')
        db.session.commit()
        flash('Kategorie byla upravena!', 'success')
        return redirect(url_for('categories'))
    return render_template('admin/edit_category.html', category=category)
 
 
@app.route('/admin/categories/delete/<int:category_id>', methods=['POST'])
@login_required
@admin_only
def delete_category(category_id):
    category = Category.query.get_or_404(category_id)
    db.session.delete(category)
    db.session.commit()
    flash('Kategorie byla smazána.', 'success')
    return redirect(url_for('categories'))
 
 
if __name__ == '__main__':
    app.run(debug=os.environ.get('FLASK_DEBUG') == '1')