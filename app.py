import os
import csv
import io
from datetime import datetime, date

from flask import (
    Flask, render_template, request, redirect, url_for, flash,
    jsonify, make_response, abort
)
from sqlalchemy import create_engine, func, case, extract, Index
from sqlalchemy.orm import scoped_session, sessionmaker, relationship
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy import Column, Integer, String, Float, Date, ForeignKey

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE_URL = os.environ.get(
    'DATABASE_URL',
    f"sqlite:///{os.path.join(BASE_DIR, 'butce.db')}"
)

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'gizli-anahtar-degistir')

engine = create_engine(
    DATABASE_URL, connect_args={"check_same_thread": False}, echo=False
)
SessionLocal = scoped_session(sessionmaker(bind=engine))
Base = declarative_base()


# ─── Models ──────────────────────────────────────────────────────────────────

class Category(Base):
    __tablename__ = 'categories'

    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False, unique=True)
    type = Column(String(10), nullable=False)

    transactions = relationship(
        'Transaction', back_populates='category', cascade="all, delete-orphan"
    )


class Transaction(Base):
    __tablename__ = 'transactions'

    id = Column(Integer, primary_key=True)
    description = Column(String(200))
    amount = Column(Float, nullable=False)
    date = Column(Date, default=date.today, index=True)
    type = Column(String(10), nullable=False)

    category_id = Column(Integer, ForeignKey('categories.id'), nullable=False, index=True)
    category = relationship('Category', back_populates='transactions')


Base.metadata.create_all(engine)


def get_session():
    return SessionLocal()


@app.teardown_appcontext
def remove_session(exception=None):
    SessionLocal.remove()


# ─── Error Handlers ─────────────────────────────────────────────────────────

@app.errorhandler(404)
def not_found(e):
    return render_template('error.html', code=404, message="Sayfa bulunamadi"), 404


@app.errorhandler(500)
def server_error(e):
    return render_template('error.html', code=500, message="Sunucu hatasi olustu"), 500


# ─── Template Filters ───────────────────────────────────────────────────────

@app.template_filter('tl')
def turk_lirasi(value):
    try:
        return f"{float(value):,.2f} TL".replace(',', 'X').replace('.', ',').replace('X', '.')
    except (TypeError, ValueError):
        return "0,00 TL"


@app.template_filter('tarih')
def tarih_format(value):
    if isinstance(value, (date, datetime)):
        return value.strftime('%d.%m.%Y')
    return str(value)


# ─── Routes ──────────────────────────────────────────────────────────────────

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

    kategori_dagilim = (
        session.query(
            Category.name,
            Category.type,
            func.sum(Transaction.amount).label('toplam')
        )
        .join(Transaction)
        .group_by(Category.id)
        .order_by(func.sum(Transaction.amount).desc())
        .all()
    )

    gider_dagilim = [{'name': k.name, 'total': k.toplam} for k in kategori_dagilim if k.type == 'Gider']
    gelir_dagilim = [{'name': k.name, 'total': k.toplam} for k in kategori_dagilim if k.type == 'Gelir']

    bugun = date.today()
    bu_ay_gelir = (
        session.query(func.coalesce(func.sum(Transaction.amount), 0.0))
        .filter(Transaction.type == 'Gelir')
        .filter(extract('year', Transaction.date) == bugun.year)
        .filter(extract('month', Transaction.date) == bugun.month)
        .scalar()
    ) or 0.0
    bu_ay_gider = (
        session.query(func.coalesce(func.sum(Transaction.amount), 0.0))
        .filter(Transaction.type == 'Gider')
        .filter(extract('year', Transaction.date) == bugun.year)
        .filter(extract('month', Transaction.date) == bugun.month)
        .scalar()
    ) or 0.0

    islem_sayisi = session.query(func.count(Transaction.id)).scalar() or 0
    kategori_sayisi = session.query(func.count(Category.id)).scalar() or 0

    return render_template(
        'index.html',
        gelir_kategorileri=gelir_kategorileri,
        gider_kategorileri=gider_kategorileri,
        toplam_bakiye=toplam_bakiye,
        toplam_gelir=toplam_gelir,
        toplam_gider=toplam_gider,
        aylik_ozet=aylik_ozet,
        son_islemler=son_islemler,
        gider_dagilim=gider_dagilim,
        gelir_dagilim=gelir_dagilim,
        bu_ay_gelir=bu_ay_gelir,
        bu_ay_gider=bu_ay_gider,
        islem_sayisi=islem_sayisi,
        kategori_sayisi=kategori_sayisi,
    )


@app.route('/islemler')
def islemler():
    session = get_session()
    categories = session.query(Category).order_by(Category.type.desc(), Category.name).all()

    tur = request.args.get('tur', '')
    kategori_id = request.args.get('kategori', '')
    arama = request.args.get('arama', '').strip()
    tarih_baslangic = request.args.get('tarih_baslangic', '')
    tarih_bitis = request.args.get('tarih_bitis', '')
    sayfa = request.args.get('sayfa', 1, type=int)
    adet = 20

    query = session.query(Transaction)

    if tur in ('Gelir', 'Gider'):
        query = query.filter(Transaction.type == tur)
    if kategori_id:
        query = query.filter(Transaction.category_id == int(kategori_id))
    if arama:
        query = query.filter(Transaction.description.ilike(f'%{arama}%'))
    if tarih_baslangic:
        try:
            query = query.filter(Transaction.date >= datetime.strptime(tarih_baslangic, '%Y-%m-%d').date())
        except ValueError:
            pass
    if tarih_bitis:
        try:
            query = query.filter(Transaction.date <= datetime.strptime(tarih_bitis, '%Y-%m-%d').date())
        except ValueError:
            pass

    toplam = query.count()
    toplam_sayfa = max(1, (toplam + adet - 1) // adet)
    sayfa = max(1, min(sayfa, toplam_sayfa))

    # Filtrelenmis toplam tutar
    filtrelenmis_gelir = (
        query.filter(Transaction.type == 'Gelir')
        .with_entities(func.coalesce(func.sum(Transaction.amount), 0.0))
        .scalar()
    ) or 0.0
    filtrelenmis_gider = (
        query.filter(Transaction.type == 'Gider')
        .with_entities(func.coalesce(func.sum(Transaction.amount), 0.0))
        .scalar()
    ) or 0.0

    islem_listesi = (
        query.order_by(Transaction.date.desc(), Transaction.id.desc())
        .offset((sayfa - 1) * adet)
        .limit(adet)
        .all()
    )

    return render_template(
        'islemler.html',
        islemler=islem_listesi,
        kategoriler=categories,
        sayfa=sayfa,
        toplam_sayfa=toplam_sayfa,
        toplam=toplam,
        tur=tur,
        kategori_id=kategori_id,
        arama=arama,
        tarih_baslangic=tarih_baslangic,
        tarih_bitis=tarih_bitis,
        filtrelenmis_gelir=filtrelenmis_gelir,
        filtrelenmis_gider=filtrelenmis_gider,
    )


@app.route('/kategori', methods=['POST'])
def kategori_ekle():
    session = get_session()
    ad = request.form.get('kategori_adi', '').strip()
    tur = request.form.get('kategori_turu')

    if not ad:
        flash('Kategori adi gerekli.', 'danger')
    elif len(ad) > 100:
        flash('Kategori adi en fazla 100 karakter olabilir.', 'danger')
    elif tur not in {'Gelir', 'Gider'}:
        flash('Kategori turu seciniz.', 'danger')
    else:
        var_olan = session.query(Category).filter(func.lower(Category.name) == ad.lower()).first()
        if var_olan:
            flash('Bu isimde bir kategori zaten var.', 'warning')
        else:
            try:
                kategori = Category(name=ad, type=tur)
                session.add(kategori)
                session.commit()
                flash('Kategori basariyla eklendi.', 'success')
            except Exception:
                session.rollback()
                flash('Kategori eklenirken bir hata olustu.', 'danger')

    return redirect(url_for('index'))


@app.route('/kategori/<int:kategori_id>/sil', methods=['POST'])
def kategori_sil(kategori_id):
    session = get_session()
    kategori = session.query(Category).filter_by(id=kategori_id).first()
    if kategori:
        try:
            session.delete(kategori)
            session.commit()
            flash(f'"{kategori.name}" kategorisi ve ilgili islemler silindi.', 'success')
        except Exception:
            session.rollback()
            flash('Kategori silinirken bir hata olustu.', 'danger')
    else:
        flash('Kategori bulunamadi.', 'danger')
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
        flash('Lutfen gecerli bir kategori secin.', 'danger')
        return redirect(url_for('index'))

    try:
        tutar_deger = float(tutar)
    except (TypeError, ValueError):
        flash('Lutfen gecerli bir tutar girin.', 'danger')
        return redirect(url_for('index'))

    if tutar_deger <= 0:
        flash('Tutar pozitif olmalidir.', 'danger')
        return redirect(url_for('index'))

    if tutar_deger > 999_999_999:
        flash('Tutar cok buyuk.', 'danger')
        return redirect(url_for('index'))

    try:
        if tarih_str:
            tarih = datetime.strptime(tarih_str, '%Y-%m-%d').date()
        else:
            tarih = date.today()
    except ValueError:
        flash('Tarih formati gecersiz.', 'danger')
        return redirect(url_for('index'))

    try:
        islem = Transaction(
            description=aciklama if aciklama else None,
            amount=tutar_deger,
            date=tarih,
            type=kategori.type,
            category=kategori,
        )
        session.add(islem)
        session.commit()
        flash('Islem basariyla eklendi.', 'success')
    except Exception:
        session.rollback()
        flash('Islem eklenirken bir hata olustu.', 'danger')

    return redirect(url_for('index'))


@app.route('/islem/<int:islem_id>/sil', methods=['POST'])
def islem_sil(islem_id):
    session = get_session()
    islem = session.query(Transaction).filter_by(id=islem_id).first()
    if islem:
        try:
            session.delete(islem)
            session.commit()
            flash('Islem silindi.', 'success')
        except Exception:
            session.rollback()
            flash('Islem silinirken bir hata olustu.', 'danger')
    else:
        flash('Islem bulunamadi.', 'danger')
    kaynak = request.form.get('kaynak', 'index')
    if kaynak == 'islemler':
        return redirect(url_for('islemler'))
    return redirect(url_for('index'))


# ─── CSV Export ──────────────────────────────────────────────────────────────

@app.route('/export/csv')
def export_csv():
    session = get_session()
    islemler = (
        session.query(Transaction)
        .order_by(Transaction.date.desc(), Transaction.id.desc())
        .all()
    )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['Tarih', 'Kategori', 'Tur', 'Aciklama', 'Tutar (TL)'])

    for islem in islemler:
        writer.writerow([
            islem.date.strftime('%d.%m.%Y'),
            islem.category.name,
            islem.type,
            islem.description or '',
            f"{islem.amount:.2f}".replace('.', ','),
        ])

    response = make_response(output.getvalue())
    response.headers['Content-Type'] = 'text/csv; charset=utf-8'
    response.headers['Content-Disposition'] = f'attachment; filename=butce_{date.today().strftime("%Y%m%d")}.csv'
    return response


# ─── API ─────────────────────────────────────────────────────────────────────

@app.route('/api/istatistik')
def api_istatistik():
    session = get_session()
    aylik = (
        session.query(
            func.strftime('%Y-%m', Transaction.date).label('ay'),
            func.sum(case((Transaction.type == 'Gelir', Transaction.amount), else_=0)).label('gelir'),
            func.sum(case((Transaction.type == 'Gider', Transaction.amount), else_=0)).label('gider'),
        )
        .group_by('ay')
        .order_by('ay')
        .all()
    )
    return jsonify({
        'labels': [r.ay for r in aylik],
        'gelir': [float(r.gelir) for r in aylik],
        'gider': [float(r.gider) for r in aylik],
    })


if __name__ == '__main__':
    debug_mode = os.environ.get('FLASK_DEBUG', 'false').lower() == 'true'
    app.run(debug=debug_mode)
