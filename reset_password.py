from getpass import getpass
from app import app
from models import db, User
from werkzeug.security import generate_password_hash

with app.app_context():
    email = input("Enter your registered email: ").strip().lower()

    user = User.query.filter_by(email=email).first()

    if not user:
        print("Account not found!")
    else:
        new_password = getpass("Enter new password: ")

        if len(new_password) < 8:
            print("Password must be at least 8 characters.")
        else:
            user.password_hash = generate_password_hash(new_password)
            db.session.commit()
            print("Password reset successfully!")