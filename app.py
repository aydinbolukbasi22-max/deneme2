import os
from datetime import datetime, date

from flask import Flask, render_template, request, redirect, url_for, flash
from sqlalchemy import create_engine, func, case
from sqlalchemy.orm import scoped_session, sessionmaker, relationship
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy import Column, Integer, String, Float, Date, ForeignKey

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE_URL = f"sqlite:///{os.path.join(BASE_DIR, 'butce.db')}"

app = Flask(__name__)
app.config['SECRET_KEY'] = 'gizli-anahtar'

engine = create_engine(
    DATABASE_URL, connect_args={"check_same_thread": False}, echo=False
)
SessionLocal = scoped_session(sessionmaker(bind=engine))
Base = declarative_base()


class Category(Base):
    __tablename__ = 'categories'

    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False, unique=True)
    type = Column(String(10), nullable=False)  # "Gelir" veya "Gider"

    transactions = relationship('Transaction', back_populates='category', cascade="all, delete-orphan")


class Transaction(Base):
    __tablename__ = 'transactions'

    id = Column(Integer, primary_key=True)
    description = Column(String(200))
    amount = Column(Float, nullable=False)
    date = Column(Date, default=date.today)
    type = Column(String(10), nullable=False)

    category_id = Column(Integer, ForeignKey('categories.id'), nullable=False)
    category = relationship('Category', back_populates='transactions')


Base.metadata.create_all(engine)


def get_session():
    return SessionLocal()


@app.teardown_appcontext
def remove_session(exception=None):
    SessionLocal.remove()


@app.route('/')
def index():
    session = get_session()
    categories = session.query(Category).order_by(Category.type.desc(), Category.name).all()
    gelir_kategorileri = [c for c in categories if c.type == 'Gelir']
    gider_kategorileri = [c for c in categories if c.type == 'Gider']

    toplam_gelir = (
        session.query(func.coalesce(func.sum(Transaction.amount), 0.0))
        .filter(Transaction.type == 'Gelir')
        .scalar()
    ) or 0.0
    toplam_gider = (
        session.query(func.coalesce(func.sum(Transaction.amount), 0.0))
        .filter(Transaction.type == 'Gider')
        .scalar()
    ) or 0.0
    toplam_bakiye = toplam_gelir - toplam_gider

    aylik_ozet = (
        session.query(
            func.strftime('%Y-%m', Transaction.date).label('ay'),
            func.sum(
                case((Transaction.type == 'Gelir', Transaction.amount), else_=0)
            ).label('gelir'),
            func.sum(
                case((Transaction.type == 'Gider', Transaction.amount), else_=0)
            ).label('gider'),
        )
        .group_by('ay')
        .order_by('ay')
        .all()
    )

    son_islemler = (
        session.query(Transaction)
        .order_by(Transaction.date.desc(), Transaction.id.desc())
        .limit(10)
        .all()
    )

    return render_template(
        'index.html',
        gelir_kategorileri=gelir_kategorileri,
        gider_kategorileri=gider_kategorileri,
        toplam_bakiye=toplam_bakiye,
        toplam_gelir=toplam_gelir,
        toplam_gider=toplam_gider,
        aylik_ozet=aylik_ozet,
        son_islemler=son_islemler,
    )


@app.route('/kategori', methods=['POST'])
def kategori_ekle():
    session = get_session()
    ad = request.form.get('kategori_adi', '').strip()
    tur = request.form.get('kategori_turu')

    if not ad:
        flash('Kategori adı gerekli.', 'danger')
    elif tur not in {'Gelir', 'Gider'}:
        flash('Kategori türü seçiniz.', 'danger')
    else:
        var_olan = session.query(Category).filter(func.lower(Category.name) == ad.lower()).first()
        if var_olan:
            flash('Bu isimde bir kategori zaten var.', 'warning')
        else:
            kategori = Category(name=ad, type=tur)
            session.add(kategori)
            session.commit()
            flash('Kategori başarıyla eklendi.', 'success')

    return redirect(url_for('index'))


@app.route('/islem', methods=['POST'])
def islem_ekle():
    session = get_session()

    kategori_id = request.form.get('kategori_id')
    aciklama = request.form.get('aciklama', '').strip()
    tutar = request.form.get('tutar')
    tarih_str = request.form.get('tarih')

    kategori = session.query(Category).filter_by(id=kategori_id).first()
    if not kategori:
        flash('Lütfen geçerli bir kategori seçin.', 'danger')
        return redirect(url_for('index'))

    try:
        tutar_deger = float(tutar)
    except (TypeError, ValueError):
        flash('Lütfen geçerli bir tutar girin.', 'danger')
        return redirect(url_for('index'))

    if tutar_deger <= 0:
        flash('Tutar pozitif olmalıdır.', 'danger')
        return redirect(url_for('index'))

    try:
        if tarih_str:
            tarih = datetime.strptime(tarih_str, '%Y-%m-%d').date()
        else:
            tarih = date.today()
    except ValueError:
        flash('Tarih formatı geçersiz.', 'danger')
        return redirect(url_for('index'))

    islem = Transaction(
        description=aciklama,
        amount=tutar_deger,
        date=tarih,
        type=kategori.type,
        category=kategori,
    )
    session.add(islem)
    session.commit()
    flash('İşlem başarıyla eklendi.', 'success')
    return redirect(url_for('index'))


@app.template_filter('tl')
def turk_lirasi(value):
    return f"{value:,.2f} TL".replace(',', 'X').replace('.', ',').replace('X', '.')


if __name__ == '__main__':
    app.run(debug=True)
