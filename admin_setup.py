
from getpass import getpass
from app import app
from models import db, User
from werkzeug.security import generate_password_hash

with app.app_context():
    existing_admin = User.query.filter_by(role="admin").first()

    if existing_admin:
        print("Admin account already exists.")
    else:
        username = input("Enter admin username: ").strip()
        email = input("Enter admin email: ").strip()
        password = getpass("Create admin password: ")

        if not username or not email or len(password) < 8:
            print("Username, email and password (minimum 8 characters) are required.")
        elif User.query.filter_by(username=username).first():
            print("Username already exists.")
        elif User.query.filter_by(email=email).first():
            print("Email already exists.")
        else:
            admin = User(
                username=username,
                email=email,
                password_hash=generate_password_hash(password),
                role="admin"
            )

            db.session.add(admin)
            db.session.commit()
            print("Admin account created successfully!")
