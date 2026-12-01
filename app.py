import os
import io
import uuid
from math import hypot, isfinite
from urllib.parse import urlparse
 
from flask import Flask, render_template, request, redirect, url_for, flash, send_file, abort, session, jsonify
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from flask_migrate import Migrate
from flask_wtf.csrf import CSRFProtect, CSRFError
from functools import wraps
import qrcode
from dotenv import load_dotenv
from PIL import Image
 
from models import db, User, Category, Station, StationImage, StationLink, Floor, MapElement
from routing import build_route, match_count
 
load_dotenv()
 
app = Flask(__name__)
 
MAX_UPLOAD_MB = 16
basedir = os.path.abspath(os.path.dirname(__file__))
database_url = os.environ.get('DATABASE_URL')
if database_url and database_url.startswith('mysql://'):
    database_url = database_url.replace('mysql://', 'mysql+pymysql://', 1)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'tajne-heslo-pro-vyvoj')
app.config['SQLALCHEMY_DATABASE_URI'] = database_url or 'sqlite:///' + os.path.join(basedir, 'database.db')
app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {'pool_pre_ping': True, 'pool_recycle': 280}
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['MAX_CONTENT_LENGTH'] = MAX_UPLOAD_MB * 1024 * 1024
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
 
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
ALLOWED_ROLES = ('teacher', 'admin')
MIN_PASSWORD_LENGTH = 8
ELEMENT_KINDS = ('room', 'wall', 'marker', 'text')
MARKER_ICONS = [
    ('🚪', 'Vchod'),
    ('⬆️', 'Schody'),
    ('↕️', 'Výtah'),
    ('🚻', 'WC'),
    ('ℹ️', 'Informace'),
    ('🍴', 'Jídelna'),
    ('🧥', 'Šatna'),
    ('⭐', 'Zajímavost')
]
MARKER_ICON_VALUES = [icon for icon, name in MARKER_ICONS]
 
db.init_app(app)
migrate = Migrate(app, db, render_as_batch=True)
CSRFProtect(app)
 
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'admin_login' 
 
os.makedirs(os.path.join(basedir, 'static', 'uploads'), exist_ok=True)
 
ERROR_PAGES = {
    400: ('Neplatný požadavek', 'Požadavek se nepodařilo zpracovat. Načtěte stránku znovu a zkuste to ještě jednou.'),
    403: ('Přístup odepřen', 'K této stránce nemáte oprávnění.'),
    404: ('Stránka nenalezena', 'Hledaná stránka neexistuje nebo byla odstraněna.'),
    405: ('Akce není povolena', 'Tato adresa nepodporuje požadovanou akci.'),
    413: ('Soubor je příliš velký', f'Nahrávaná data překročila povolený limit {MAX_UPLOAD_MB} MB.'),
    500: ('Chyba serveru', 'Něco se pokazilo. Zkuste to prosím za chvíli znovu.')
}
 
 
def show_error(error):
    code = getattr(error, 'code', None) or 500
    title, message = ERROR_PAGES.get(code, ERROR_PAGES[500])
    if isinstance(error, CSRFError):
        message = 'Platnost formuláře vypršela. Načtěte stránku znovu a odešlete ho ještě jednou.'
    if code == 500:
        db.session.rollback()
    if request.is_json:
        return jsonify(ok=False, error=message), code
    return render_template('errors/error.html', code=code, title=title, message=message), code
 
 
for error_code in ERROR_PAGES:
    app.register_error_handler(error_code, show_error)
 
 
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
 
 
def is_valid_url(url):
    parsed = urlparse(url)
    return parsed.scheme in ('http', 'https') and bool(parsed.netloc)
 
 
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
 
 
def set_video_url(station, value):
    value = (value or '').strip()
    if not value:
        station.video_url = None
    elif is_valid_url(value):
        station.video_url = value
    else:
        flash('Neplatný odkaz na video, musí začínat http:// nebo https://.', 'error')
 
 
def save_links(station, titles, urls):
    for title, url in zip(titles, urls):
        title = title.strip()
        url = url.strip()
        if not url:
            continue
        if not is_valid_url(url):
            flash(f'Odkaz "{url}" nebyl uložen, musí začínat http:// nebo https://.', 'error')
            continue
        db.session.add(StationLink(station_id=station.id, title=title or url, url=url))


def save_plan(file):
    if not allowed_file(file.filename):
        return None
    try:
        image = Image.open(file.stream)
        width, height = image.size
        image.verify()
    except Exception:
        return None
    file.stream.seek(0)
    ext = file.filename.rsplit('.', 1)[1].lower()
    filename = f"{uuid.uuid4().hex}.{ext}"
    file.save(os.path.join(app.root_path, 'static', 'uploads', filename))
    return {'filename': filename, 'width': width, 'height': height}


def remove_upload(filename):
    if not filename:
        return
    file_path = os.path.join(app.root_path, 'static', 'uploads', filename)
    if os.path.exists(file_path):
        os.remove(file_path)


def pick_floor(floors, floor_id, station_id):
    for floor in floors:
        if floor.id == floor_id:
            return floor
    if station_id:
        element = MapElement.query.filter_by(station_id=station_id).first()
        if element:
            return element.floor
    for floor in floors:
        if floor.level == 0:
            return floor
    return floors[0] if floors else None

def clean_element(item, floor, station_ids):
    if not isinstance(item, dict) or item.get('kind') not in ELEMENT_KINDS:
        return None
    try:
        values = {key: round(float(item.get(key) or 0), 1) for key in ('x', 'y', 'width', 'height', 'x2', 'y2')}
    except (TypeError, ValueError):
        return None
    if not all(isfinite(v) for v in values.values()):
        return None

    kind = item['kind']
    limit_x = floor.width + 1
    limit_y = floor.height + 1
    if not (0 <= values['x'] <= limit_x and 0 <= values['y'] <= limit_y):
        return None
    if kind == 'room':
        if values['width'] < 5 or values['height'] < 5:
            return None
        if values['x'] + values['width'] > limit_x or values['y'] + values['height'] > limit_y:
            return None
    if kind == 'wall':
        if not (0 <= values['x2'] <= limit_x and 0 <= values['y2'] <= limit_y):
            return None
        if hypot(values['x2'] - values['x'], values['y2'] - values['y']) < 5:
            return None

    station_id = item.get('station_id')
    if kind not in ('room', 'marker') or not isinstance(station_id, int) or station_id not in station_ids:
        station_id = None
    icon = item.get('icon') if kind == 'marker' and item.get('icon') in MARKER_ICON_VALUES else ''
    label = str(item.get('label') or '').strip()[:100]
    return MapElement(floor_id=floor.id, kind=kind, station_id=station_id, label=label, icon=icon, **values)

 
 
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
    interest_ids = session.get('interests', [])
    matches_interests = any(cat.id in interest_ids for cat in station.categories)
    return render_template('visitor/station_detail.html', station=station, related=related, matches_interests=matches_interests)
 
 
@app.route('/qr/<qr_code>')
def qr_redirect(qr_code):
    station = Station.query.filter_by(qr_code=qr_code).first_or_404()
    if station.is_active:
        session['current'] = station.id
        visited = session.get('visited', [])
        if station.id not in visited:
            visited.append(station.id)
            session['visited'] = visited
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
 
 
@app.route('/admin/password', methods=['GET', 'POST'])
@login_required
@admin_required
def change_password():
    if request.method == 'POST':
        current_password = request.form.get('current_password', '')
        new_password = request.form.get('new_password', '')
        confirm_password = request.form.get('confirm_password', '')
        if not current_user.check_password(current_password):
            flash('Současné heslo není správné.', 'error')
        elif len(new_password) < MIN_PASSWORD_LENGTH:
            flash(f'Nové heslo musí mít alespoň {MIN_PASSWORD_LENGTH} znaků.', 'error')
        elif new_password != confirm_password:
            flash('Hesla se neshodují.', 'error')
        else:
            current_user.set_password(new_password)
            db.session.commit()
            flash('Heslo bylo změněno.', 'success')
            return redirect(url_for('admin'))
    return render_template('admin/change_password.html')
 
 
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
            order=request.form.get('order', 0, type=int),
            room_number=request.form.get('room_number'),
            description=request.form.get('description'),
            equipment=request.form.get('equipment'),
            projects=request.form.get('projects'),
            contact_person=request.form.get('contact_person'),
            contact_email=request.form.get('contact_email'),
            qr_code=uuid.uuid4().hex[:12]
        )
        set_video_url(station, request.form.get('video_url'))
        selected_ids = [int(i) for i in request.form.getlist('categories')]
        station.categories = Category.query.filter(Category.id.in_(selected_ids)).all()
 
        db.session.add(station)
        db.session.commit()
 
        save_photos(station, request.files.getlist('new_photos'))
        save_links(station, request.form.getlist('new_link_title'), request.form.getlist('new_link_url'))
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
        station.order = request.form.get('order', 0, type=int)
        station.room_number = request.form.get('room_number')
        station.description = request.form.get('description')
        station.equipment = request.form.get('equipment')
        station.projects = request.form.get('projects')
        station.contact_person = request.form.get('contact_person')
        station.contact_email = request.form.get('contact_email')
        station.is_active = 'is_active' in request.form
        set_video_url(station, request.form.get('video_url'))
 
        for photo_id in request.form.getlist('delete_photos'):
            photo = StationImage.query.filter_by(id=int(photo_id), station_id=station.id).first()
            if photo:
                file_path = os.path.join(app.root_path, 'static', 'uploads', photo.filename)
                if os.path.exists(file_path):
                    os.remove(file_path)
                db.session.delete(photo)
 
        primary_id = request.form.get('primary_photo', type=int)
        if primary_id:
            for img in station.images:
                img.is_primary = (img.id == primary_id)
 
        for link_id in request.form.getlist('delete_links'):
            link = StationLink.query.filter_by(id=int(link_id), station_id=station.id).first()
            if link:
                db.session.delete(link)
 
        save_photos(station, request.files.getlist('new_photos'))
        save_links(station, request.form.getlist('new_link_title'), request.form.getlist('new_link_url'))
 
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
 
 
@app.route('/admin/users')
@login_required
@admin_only
def users():
    all_users = User.query.order_by(User.username).all()
    return render_template('admin/users.html', users=all_users)
 
 
@app.route('/admin/users/new', methods=['GET', 'POST'])
@login_required
@admin_only
def new_user():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')
        role = request.form.get('role', 'teacher')
        if role not in ALLOWED_ROLES:
            role = 'teacher'
        if not username or not email:
            flash('Vyplňte uživatelské jméno a e-mail.', 'error')
        elif len(password) < MIN_PASSWORD_LENGTH:
            flash(f'Heslo musí mít alespoň {MIN_PASSWORD_LENGTH} znaků.', 'error')
        elif User.query.filter_by(username=username).first():
            flash('Uživatelské jméno už existuje.', 'error')
        elif User.query.filter_by(email=email).first():
            flash('Uživatel s tímto e-mailem už existuje.', 'error')
        else:
            user = User(username=username, email=email, role=role)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            flash('Uživatel byl vytvořen!', 'success')
            return redirect(url_for('users'))
    return render_template('admin/new_user.html')
 
 
@app.route('/admin/users/delete/<int:user_id>', methods=['POST'])
@login_required
@admin_only
def delete_user(user_id):
    user = User.query.get_or_404(user_id)
    if user.id == current_user.id:
        flash('Nemůžete smazat sami sebe.', 'error')
        return redirect(url_for('users'))
    db.session.delete(user)
    db.session.commit()
    flash('Uživatel byl smazán.', 'success')
    return redirect(url_for('users'))
 
 
@app.route('/interests', methods=['GET', 'POST'])
def interests():
    if request.method == 'POST':
        selected_ids = request.form.getlist('categories', type=int)
        valid = Category.query.filter(Category.id.in_(selected_ids)).all()
        session['interests'] = [c.id for c in valid]
        return redirect(url_for('my_route'))
    categories = Category.query.all()
    return render_template('visitor/interests.html', categories=categories, selected=session.get('interests', []))
 
 
@app.route('/route')
def my_route():
    interest_ids = session.get('interests', [])
    visited_ids = session.get('visited', [])
    current_id = session.get('current')
    current = Station.query.get(current_id) if current_id else None
    stations = build_route(interest_ids, current)
    chosen = Category.query.filter(Category.id.in_(interest_ids)).all() if interest_ids else []
    matches = {s.id: match_count(s, interest_ids) for s in stations}
    next_station = next((s for s in stations if s.id not in visited_ids), None)
    return render_template('visitor/route.html',
                           route=stations,
                           chosen=chosen,
                           matches=matches,
                           visited=visited_ids,
                           current=current,
                           next_station=next_station)
 
 
@app.route('/visited/<int:station_id>', methods=['POST'])
def toggle_visited(station_id):
    Station.query.get_or_404(station_id)
    visited = session.get('visited', [])
    if station_id in visited:
        visited.remove(station_id)
    else:
        visited.append(station_id)
    session['visited'] = visited
    return redirect(url_for('my_route'))
 
 
@app.route('/route/reset', methods=['POST'])
def reset_route():
    session.pop('interests', None)
    session.pop('visited', None)
    session.pop('current', None)
    return redirect(url_for('index'))
 
 
@app.route('/map')
def school_map():
    all_floors = Floor.query.order_by(Floor.level).all()
    focus_id = request.args.get('station', type=int)
    current_id = session.get('current')
    highlight_id = focus_id or current_id
    floor = pick_floor(all_floors, request.args.get('floor', type=int), highlight_id)
    highlight_station = Station.query.get(highlight_id) if highlight_id else None

    route_numbers = {}
    interest_ids = session.get('interests', [])
    if interest_ids:
        current = Station.query.get(current_id) if current_id else None
        route_stations = build_route(interest_ids, current)
        route_numbers = {s.id: i for i, s in enumerate(route_stations, start=1)}

    data = None
    listing = []
    if floor:
        elements = [e.to_dict() for e in floor.elements]
        station_ids = {e['station_id'] for e in elements if e['station_id']}
        stations_info = {}
        if station_ids:
            active = Station.query.filter(Station.id.in_(station_ids), Station.is_active == True).all()
            for station in active:
                color = station.categories[0].color if station.categories else '#9CA3AF'
                stations_info[station.id] = {
                    'name': station.name,
                    'color': color,
                    'url': url_for('station_detail', station_id=station.id)
                }
                listing.append({
                    'name': station.name,
                    'url': url_for('station_detail', station_id=station.id),
                    'number': route_numbers.get(station.id)
                })
        data = {
            'width': floor.width,
            'height': floor.height,
            'elements': elements,
            'stations': stations_info,
            'numbers': route_numbers,
            'highlight': highlight_id
        }
    return render_template('visitor/school_map.html',
                           floors=all_floors,
                           floor=floor,
                           data=data,
                           listing=listing,
                           highlight_station=highlight_station)
 
 
@app.route('/admin/map')
@login_required
@admin_only
def floors():
    all_floors = Floor.query.order_by(Floor.level).all()
    return render_template('admin/floors.html', floors=all_floors)
 
 
@app.route('/admin/map/floor/new', methods=['GET', 'POST'])
@app.route('/admin/map/floor/<int:floor_id>/edit', methods=['GET', 'POST'])
@login_required
@admin_only
def floor_form(floor_id=None):
    floor = Floor.query.get_or_404(floor_id) if floor_id else None
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        level = request.form.get('level', 0, type=int)
        width = request.form.get('width', 1000, type=int)
        height = request.form.get('height', 700, type=int)
        file = request.files.get('plan_image')
        plan = None
        error = None
        if not name:
            error = 'Vyplňte název patra.'
        elif not (200 <= width <= 5000 and 200 <= height <= 5000):
            error = 'Rozměry plátna musí být mezi 200 a 5000 px.'
        elif file and file.filename:
            plan = save_plan(file)
            if plan is None:
                error = 'Podklad musí být platný obrázek (png, jpg, jpeg, gif, webp).'
        if error:
            flash(error, 'error')
            return render_template('admin/floor_form.html', floor=floor)

        if floor is None:
            floor = Floor()
            db.session.add(floor)
        old_width = floor.width or width
        old_height = floor.height or height

        if plan:
            remove_upload(floor.plan_image)
            floor.plan_image = plan['filename']
            width, height = plan['width'], plan['height']
        elif request.form.get('remove_plan') and floor.plan_image:
            remove_upload(floor.plan_image)
            floor.plan_image = None

        for element in floor.elements:
            element.x = (element.x or 0) * width / old_width
            element.width = (element.width or 0) * width / old_width
            element.x2 = (element.x2 or 0) * width / old_width
            element.y = (element.y or 0) * height / old_height
            element.height = (element.height or 0) * height / old_height
            element.y2 = (element.y2 or 0) * height / old_height

        floor.name = name
        floor.level = level
        floor.width = width
        floor.height = height
        db.session.commit()
        flash('Patro bylo uloženo.', 'success')
        return redirect(url_for('map_editor', floor_id=floor.id))
    return render_template('admin/floor_form.html', floor=floor)
 
 
@app.route('/admin/map/floor/<int:floor_id>/delete', methods=['POST'])
@login_required
@admin_only
def delete_floor(floor_id):
    floor = Floor.query.get_or_404(floor_id)
    remove_upload(floor.plan_image)
    db.session.delete(floor)
    db.session.commit()
    flash('Patro bylo smazáno.', 'success')
    return redirect(url_for('floors'))
 
 
@app.route('/admin/map/floor/<int:floor_id>/editor')
@login_required
@admin_only
def map_editor(floor_id):
    floor = Floor.query.get_or_404(floor_id)
    stations = Station.query.order_by(Station.name).all()
    stations_info = {
        s.id: {'name': s.name, 'color': s.categories[0].color if s.categories else '#9CA3AF'}
        for s in stations
    }
    config = {
        'width': floor.width,
        'height': floor.height,
        'elements': [e.to_dict() for e in floor.elements],
        'stations': stations_info,
        'saveUrl': url_for('save_elements', floor_id=floor.id)
    }
    return render_template('admin/map_editor.html',
                           floor=floor,
                           stations=stations,
                           icons=MARKER_ICONS,
                           config=config)
 
 
@app.route('/admin/map/floor/<int:floor_id>/elements', methods=['POST'])
@login_required
@admin_only
def save_elements(floor_id):
    floor = Floor.query.get_or_404(floor_id)
    data = request.get_json(silent=True) or {}
    items = data.get('elements')
    if not isinstance(items, list) or len(items) > 500:
        return jsonify(ok=False, error='Neplatná data.'), 400

    station_ids = {s.id for s in Station.query.all()}
    cleaned = []
    for item in items:
        element = clean_element(item, floor, station_ids)
        if element is None:
            return jsonify(ok=False, error='Některý prvek má neplatné hodnoty.'), 400
        cleaned.append(element)

    MapElement.query.filter_by(floor_id=floor.id).delete()
    db.session.add_all(cleaned)
    db.session.commit()
    return jsonify(ok=True)
 
 
if __name__ == '__main__':
    app.run(debug=os.environ.get('FLASK_DEBUG') == '1')