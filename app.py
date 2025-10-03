from flask import Flask, render_template, request, redirect, url_for, session, flash, g
import sqlite3
import hashlib
import os

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "default_secret_key")

DATA_DIRECTORY = "/data"
DATABASE = DATA_DIRECTORY + 'restaurant_reviews.db'

os.system("mkdir " + DATA_DIRECTORY)

def get_db():
    db = getattr(g, '_database', None)
    if db is None:
        db = g._database = sqlite3.connect(DATABASE)
        db.row_factory = sqlite3.Row
    return db

@app.teardown_appcontext
def close_connection(exception):
    db = getattr(g, '_database', None)
    if db is not None:
        db.close()

def init_db():
    with app.app_context():
        db = get_db()
        db.executescript('''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            
            CREATE TABLE IF NOT EXISTS restaurants (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                address TEXT NOT NULL,
                cuisine_type TEXT,
                phone TEXT,
                description TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            
            CREATE TABLE IF NOT EXISTS reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                restaurant_id INTEGER NOT NULL,
                rating INTEGER NOT NULL CHECK (rating >= 1 AND rating <= 5),
                review_text TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users (id),
                FOREIGN KEY (restaurant_id) REFERENCES restaurants (id),
                UNIQUE(user_id, restaurant_id)
            );
            
            CREATE TABLE IF NOT EXISTS visits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                restaurant_id INTEGER NOT NULL,
                visit_date DATE NOT NULL,
                notes TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users (id),
                FOREIGN KEY (restaurant_id) REFERENCES restaurants (id)
            );
            
            INSERT OR IGNORE INTO restaurants (name, address, cuisine_type, phone, description) VALUES
            ('Mario''s Italian Kitchen', '123 Main St, Anytown', 'Italian', '555-0101', 'Authentic Italian cuisine with homemade pasta'),
            ('Sakura Sushi', '456 Oak Ave, Anytown', 'Japanese', '555-0102', 'Fresh sushi and traditional Japanese dishes'),
            ('The Burger Joint', '789 Pine Rd, Anytown', 'American', '555-0103', 'Gourmet burgers and craft beer'),
            ('Spice Garden', '321 Elm St, Anytown', 'Indian', '555-0104', 'Authentic Indian spices and flavors'),
            ('Café Paris', '654 Maple Dr, Anytown', 'French', '555-0105', 'Classic French bistro atmosphere');
        ''')
        db.commit()

def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()

def login_required(f):
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('Please log in to access this page.', 'error')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    decorated_function.__name__ = f.__name__
    return decorated_function

@app.route('/')
def index():
    db = get_db()
    restaurants = db.execute('''
        SELECT r.*, 
               COALESCE(AVG(CAST(rv.rating AS FLOAT)), 0) as avg_rating,
               COUNT(rv.id) as review_count
        FROM restaurants r
        LEFT JOIN reviews rv ON r.id = rv.restaurant_id
        GROUP BY r.id
        ORDER BY avg_rating DESC, review_count DESC
    ''').fetchall()
    
    return render_template("index.html", restaurants=restaurants)

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        email = request.form['email']
        password = request.form['password']
        
        if not username or not email or not password:
            flash('All fields are required.', 'error')
            return render_template("register.html")
        
        db = get_db()
        try:
            db.execute('INSERT INTO users (username, email, password) VALUES (?, ?, ?)',
                      (username, email, hash_password(password)))
            db.commit()
            flash('Registration successful! Please log in.', 'success')
            return redirect(url_for('login'))
        except sqlite3.IntegrityError:
            flash('Username or email already exists.', 'error')
    
    return render_template("register.html")

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        
        db = get_db()
        user = db.execute('SELECT * FROM users WHERE username = ? AND password = ?', (username, hash_password(password))).fetchone()

        if user:
            session['user_id'] = user['id']
            session['username'] = user['username']
            flash('Login successful!', 'success')
            return redirect(url_for('index'))
        else:
            flash('Invalid username or password.', 'error')
    
    return render_template("login.html")

@app.route('/logout')
def logout():
    session.clear()
    flash('You have been logged out.', 'info')
    return redirect(url_for('index'))

@app.route('/restaurant/<int:restaurant_id>')
def restaurant_detail(restaurant_id):
    db = get_db()
    restaurant = db.execute('SELECT * FROM restaurants WHERE id = ' + str(restaurant_id)).fetchone()
    
    if not restaurant:
        flash('Restaurant not found.', 'error')
        return redirect(url_for('index'))
    
    reviews = db.execute('''
        SELECT rv.*, u.username
        FROM reviews rv
        JOIN users u ON rv.user_id = u.id
        WHERE rv.restaurant_id = ?
        ORDER BY rv.created_at DESC
    ''', (restaurant_id,)).fetchall()
    
    avg_rating = db.execute('SELECT AVG(CAST(rating AS FLOAT)) as avg FROM reviews WHERE restaurant_id = ?', 
                           (restaurant_id,)).fetchone()['avg'] or 0
    
    user_review = None
    user_visits = []
    if 'user_id' in session:
        user_review = db.execute('SELECT * FROM reviews WHERE user_id = ? AND restaurant_id = ?',
                                (session['user_id'], restaurant_id)).fetchone()
        user_visits = db.execute('SELECT * FROM visits WHERE user_id = ? AND restaurant_id = ? ORDER BY visit_date DESC',
                                (session['user_id'], restaurant_id)).fetchall()
    
    error = request.args.get("error")
    return render_template("details.html", 
                                 restaurant=restaurant, 
                                 reviews=reviews, 
                                 avg_rating=avg_rating,
                                 user_review=user_review,
                                 user_visits=user_visits,
                                 error=error)

@app.route('/add_review/<int:restaurant_id>', methods=['POST'])
@login_required
def add_review(restaurant_id):
    rating = int(request.form['rating'])
    review_text = request.form['review_text']
    
    if rating < 1 or rating > 5:
        error = '<b style="color: red">Rating must be between 1 and 5!</b>'
        return redirect('/restaurant/' + str(restaurant_id) + '?error=' + error)
    
    db = get_db()
    try:
        db.execute('INSERT INTO reviews (user_id, restaurant_id, rating, review_text) VALUES (?, ?, ?, ?)',
                  (session['user_id'], restaurant_id, rating, review_text))
        db.commit()
        flash('Review added successfully!', 'success')
    except sqlite3.IntegrityError:
        flash('You have already reviewed this restaurant.', 'error')
    
    return redirect(url_for('restaurant_detail', restaurant_id=restaurant_id))

@app.route('/update_review/<int:restaurant_id>', methods=['POST'])
@login_required
def update_review(restaurant_id):
    rating = int(request.form['rating'])
    review_text = request.form['review_text']
    
    if rating < 1 or rating > 5:
        error = '<b style="color: red">Rating must be between 1 and 5!</b>'
        return redirect('/restaurant/' + str(restaurant_id) + '?error=' + error)
    
    db = get_db()
    db.execute('UPDATE reviews SET rating = ?, review_text = ? WHERE user_id = ? AND restaurant_id = ?',
              (rating, review_text, session['user_id'], restaurant_id))
    db.commit()
    flash('Review updated successfully!', 'success')
    
    return redirect(url_for('restaurant_detail', restaurant_id=restaurant_id))

@app.route('/add_visit/<int:restaurant_id>', methods=['POST'])
@login_required
def add_visit(restaurant_id):
    visit_date = request.form['visit_date']
    notes = request.form['notes']
    
    db = get_db()
    db.execute('INSERT INTO visits (user_id, restaurant_id, visit_date, notes) VALUES (?, ?, ?, ?)',
              (session['user_id'], restaurant_id, visit_date, notes))
    db.commit()
    flash('Visit logged successfully!', 'success')
    
    return redirect(url_for('restaurant_detail', restaurant_id=restaurant_id))

@app.route('/my_visits')
@login_required
def my_visits():
    db = get_db()
    visits = db.execute('''
        SELECT v.*, r.name as restaurant_name, r.address
        FROM visits v
        JOIN restaurants r ON v.restaurant_id = r.id
        WHERE v.user_id = ?
        ORDER BY v.visit_date DESC
    ''', (session['user_id'],)).fetchall()
    
    return render_template("visits.html", visits=visits)

@app.route('/my_reviews')
@login_required
def my_reviews():
    db = get_db()
    reviews = db.execute('''
        SELECT rv.*, r.name as restaurant_name, r.address
        FROM reviews rv
        JOIN restaurants r ON rv.restaurant_id = r.id
        WHERE rv.user_id = ?
        ORDER BY rv.created_at DESC
    ''', (session['user_id'],)).fetchall()

    return render_template("reviews.html", reviews=reviews)

if __name__ == '__main__':
    init_db()
    debug = os.environ.get("DEBUG") == "true"
    app.run("0.0.0.0", debug=debug, port=80)