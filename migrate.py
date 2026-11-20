import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

from sqlalchemy import inspect, text

from app import app
from models import db


def migrate():
    with app.app_context():
        db.create_all()
        print("✓ Tabulky zkontrolovány, chybějící byly vytvořeny.")

        if 'map_room' in inspect(db.engine).get_table_names():
            db.session.execute(text(
                "INSERT INTO map_element (floor_id, station_id, kind, label, x, y, width, height) "
                "SELECT floor_id, station_id, 'room', label, x, y, width, height FROM map_room"
            ))
            db.session.execute(text('DROP TABLE map_room'))
            db.session.commit()
            print("✓ Místnosti ze staré tabulky map_room převedeny do map_element.")

        columns = [c['name'] for c in inspect(db.engine).get_columns('station')]
        if 'video_url' not in columns:
            db.session.execute(text('ALTER TABLE station ADD COLUMN video_url VARCHAR(500)'))
            db.session.commit()
            print("✓ Sloupec video_url přidán do tabulky station.")
        else:
            print("  Sloupec video_url už existuje.")


if __name__ == '__main__':
    migrate()