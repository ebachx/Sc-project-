import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

from sqlalchemy import inspect, text

from app import app
from models import db


def migrate():
    with app.app_context():
        db.create_all()
        print("Tabulky zkontrolovány (station_link vytvořena, pokud chyběla).")

        columns = [c['name'] for c in inspect(db.engine).get_columns('station')]
        if 'video_url' not in columns:
            db.session.execute(text('ALTER TABLE station ADD COLUMN video_url VARCHAR(500)'))
            db.session.commit()
            print("Sloupec video_url přidán do tabulky station.")
        else:
            print("Sloupec video_url už existuje.")


if __name__ == '__main__':
    migrate()