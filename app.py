import os
import sqlite3
import hashlib
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, session, g

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'dev-key-change-in-production')

DATABASE = os.path.join(os.path.dirname(__file__), 'gitreal.db')

BLOCKED_WORDS = ['fuck', 'shit', 'ass', 'bitch', 'damn', 'crap', 'dick', 'bastard']

def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close_db(exception):
    db = g.pop('db', None)
    if db is not None:
        db.close()

def init_db():
    with app.app_context():
        db = get_db()
        db.executescript('''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                content TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users (id)
            );
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                post_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                content TEXT NOT NULL,
                parent_id INTEGER DEFAULT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (post_id) REFERENCES posts (id),
                FOREIGN KEY (user_id) REFERENCES users (id),
                FOREIGN KEY (parent_id) REFERENCES comments (id)
            );
            CREATE TABLE IF NOT EXISTS reactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                post_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                emoji TEXT NOT NULL DEFAULT '🔥',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(post_id, user_id, emoji),
                FOREIGN KEY (post_id) REFERENCES posts (id),
                FOREIGN KEY (user_id) REFERENCES users (id)
            );
        ''')
        db.commit()

init_db()

def contains_blocked(text):
    lower = text.lower()
    for word in BLOCKED_WORDS:
        if word in lower:
            return True
    return False

def get_user():
    if 'user_id' in session:
        db = get_db()
        return db.execute('SELECT * FROM users WHERE id = ?', (session['user_id'],)).fetchone()
    return None

@app.route('/')
def feed():
    db = get_db()
    posts = db.execute('''
        SELECT p.id, p.content, p.created_at, u.username,
               (SELECT COUNT(*) FROM reactions WHERE post_id = p.id) AS reaction_count,
               (SELECT COUNT(*) FROM comments WHERE post_id = p.id) AS comment_count
        FROM posts p
        JOIN users u ON p.user_id = u.id
        ORDER BY p.created_at DESC
    ''').fetchall()
    user = get_user()
    return render_template('feed.html', posts=posts, user=user)

@app.route('/posts/<int:post_id>')
def post_detail(post_id):
    db = get_db()
    post = db.execute('''
        SELECT p.id, p.content, p.created_at, u.username
        FROM posts p
        JOIN users u ON p.user_id = u.id
        WHERE p.id = ?
    ''', (post_id,)).fetchone()
    if not post:
        return redirect(url_for('feed'))
    comments = db.execute('''
        SELECT c.id, c.content, c.created_at, c.parent_id, u.username
        FROM comments c
        JOIN users u ON c.user_id = u.id
        WHERE c.post_id = ?
        ORDER BY c.created_at ASC
    ''', (post_id,)).fetchall()
    reactions = db.execute('''
        SELECT r.emoji, COUNT(*) as cnt
        FROM reactions r
        WHERE r.post_id = ?
        GROUP BY r.emoji
    ''', (post_id,)).fetchall()
    user = get_user()
    return render_template('post.html', post=post, comments=comments, reactions=reactions, user=user)

@app.route('/post/new', methods=['GET', 'POST'])
def new_post():
    user = get_user()
    if not user:
        return redirect(url_for('login'))
    if request.method == 'POST':
        content = request.form.get('content', '').strip()
        if not content:
            return render_template('new_post.html', error='Content cannot be empty.', user=user)
        if contains_blocked(content):
            return render_template('new_post.html', error='Your post contains inappropriate language.', user=user)
        db = get_db()
        db.execute('INSERT INTO posts (user_id, content) VALUES (?, ?)', (user['id'], content))
        db.commit()
        return redirect(url_for('feed'))
    return render_template('new_post.html', user=user)

@app.route('/posts/<int:post_id>/comment', methods=['POST'])
def add_comment(post_id):
    user = get_user()
    if not user:
        return redirect(url_for('login'))
    content = request.form.get('content', '').strip()
    parent_id = request.form.get('parent_id', None)
    if not content:
        return redirect(url_for('post_detail', post_id=post_id))
    if contains_blocked(content):
        return redirect(url_for('post_detail', post_id=post_id))
    db = get_db()
    if parent_id:
        db.execute('INSERT INTO comments (post_id, user_id, content, parent_id) VALUES (?, ?, ?, ?)',
                   (post_id, user['id'], content, int(parent_id)))
    else:
        db.execute('INSERT INTO comments (post_id, user_id, content) VALUES (?, ?, ?)',
                   (post_id, user['id'], content))
    db.commit()
    return redirect(url_for('post_detail', post_id=post_id))

@app.route('/posts/<int:post_id>/react', methods=['POST'])
def react(post_id):
    user = get_user()
    if not user:
        return redirect(url_for('login'))
    emoji = request.form.get('emoji', '🔥')
    db = get_db()
    try:
        db.execute('INSERT INTO reactions (post_id, user_id, emoji) VALUES (?, ?, ?)',
                   (post_id, user['id'], emoji))
        db.commit()
    except sqlite3.IntegrityError:
        pass  # already reacted with this emoji
    return redirect(url_for('post_detail', post_id=post_id))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()
        if not username or not password:
            return render_template('login.html', error='Please fill in all fields.')
        db = get_db()
        user = db.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
        if user:
            pw_hash = hashlib.sha256(password.encode()).hexdigest()
            if user['password_hash'] == pw_hash:
                session['user_id'] = user['id']
                return redirect(url_for('feed'))
        return render_template('login.html', error='Invalid username or password.')
    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()
        if not username or not password:
            return render_template('register.html', error='Please fill in all fields.')
        if len(username) < 3 or len(password) < 4:
            return render_template('register.html', error='Username must be 3+ chars, password 4+ chars.')
        db = get_db()
        existing = db.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()
        if existing:
            return render_template('register.html', error='Username already taken.')
        pw_hash = hashlib.sha256(password.encode()).hexdigest()
        db.execute('INSERT INTO users (username, password_hash) VALUES (?, ?)', (username, pw_hash))
        db.commit()
        user = db.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
        session['user_id'] = user['id']
        return redirect(url_for('feed'))
    return render_template('register.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('feed'))

if __name__ == '__main__':
    app.run(debug=True)
# works
