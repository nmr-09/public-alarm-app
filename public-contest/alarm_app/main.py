import os
import requests
import secrets
import logging
import sys
from datetime import datetime
from pathlib import Path
from google import genai
from dotenv import load_dotenv
from flask import Flask, render_template, request, redirect, url_for, jsonify, flash
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from sqlalchemy import inspect as sqlalchemy_inspect, text
from sqlalchemy.exc import SQLAlchemyError

try:
    import sqlalchemy_libsql
except ImportError:
    pass

# ==========================================
# ログの詳細出力設定 (Render等のLogタブで詳細に出力させる)
# ==========================================
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s [%(levelname)s] %(name)s (Line: %(lineno)d) - %(message)s',
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger(__name__)


def log_http_failure(service, response, *, attempt=None, context=None):
    """外部サービスの失敗を、秘密情報や本文を含めずに記録する。"""
    status = response.status_code
    if status in (401, 403):
        category = "認証・権限エラー"
    elif status == 429:
        category = "レート制限"
    elif 400 <= status < 500:
        category = "リクエストエラー"
    elif status >= 500:
        category = "外部サービス障害"
    else:
        category = "想定外のHTTP応答"

    details = [f"service={service}", f"category={category}", f"status={status}"]
    if attempt is not None:
        details.append(f"attempt={attempt}")
    if context:
        details.append(context)
    request_id = response.headers.get("x-request-id") or response.headers.get("x-line-request-id")
    if request_id:
        details.append(f"request_id={request_id}")
    logger.error("外部サービスへのリクエストに失敗しました: %s", ", ".join(details))


def log_request_exception(service, error, *, attempt=None, context=None):
    """通信例外を原因別に記録する。"""
    if isinstance(error, requests.Timeout):
        category = "タイムアウト"
    elif isinstance(error, requests.ConnectionError):
        category = "接続エラー"
    elif isinstance(error, requests.RequestException):
        category = "HTTP通信エラー"
    else:
        category = "予期しない例外"

    details = [f"service={service}", f"category={category}", f"exception={type(error).__name__}"]
    if attempt is not None:
        details.append(f"attempt={attempt}")
    if context:
        details.append(context)
    logger.exception("外部サービス呼び出しに失敗しました: %s", ", ".join(details))

# ==========================================
# 1. アプリケーション初期設定
# ==========================================
load_dotenv(Path(__file__).resolve().parents[1] / '.env')
app = Flask(__name__, template_folder="../templates", static_folder="../static")

app.config['SECRET_KEY'] = os.getenv('SECRET_KEY') or secrets.token_hex(32)
app.config['LINE_ADD_FRIEND_URL'] = os.getenv('LINE_ADD_FRIEND_URL', '')

# ==========================================
# データベース接続設定の切り替え
# ==========================================
database_url = os.getenv("DATABASE_URL")
turso_auth_token = os.getenv("TURSO_AUTH_TOKEN")

if database_url and turso_auth_token:
    # ▼▼▼ 必ずここを追加してください（プラグインエラー回避のため） ▼▼▼
    import sqlalchemy_libsql
    
    # --- Render環境（Tursoに直接接続） ---
    db_url = database_url
    if db_url.startswith("libsql://"):
        db_url = db_url.replace("libsql://", "sqlite+libsql://", 1)
    elif db_url.startswith("https://"):
        db_url = db_url.replace("https://", "sqlite+libsql://", 1)

    app.config['SQLALCHEMY_DATABASE_URI'] = f'{db_url}?secure=true'
    app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
        'connect_args': {
            'auth_token': turso_auth_token,
            'check_same_thread': False,
        }
    }
    logger.info("🌐 [DB] Tursoデータベースへ接続します。")
else:
    # --- ローカル環境（ローカルのSQLiteファイルを使用） ---
    app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///alarm.db'
    logger.info("📁 [DB] ローカルSQLite (alarm.db) へ接続します。")

app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)
user_group = db.Table(
    'user_group',
    db.Column('user_id', db.Integer, db.ForeignKey('user.id'), primary_key=True),
    db.Column('group_id', db.Integer, db.ForeignKey('groups.id'), primary_key=True)
)

login_manager = LoginManager()
login_manager.login_view = 'login'

api_key = os.getenv("GOOGLE_API_KEY")
client = genai.Client(api_key=api_key) if api_key else None

# ==========================================
# 2. データベースモデル定義
# ==========================================
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(150), unique=True, nullable=False)
    password = db.Column(db.String(150), nullable=False)
    auth_version = db.Column(db.Integer, nullable=False, default=0, server_default='0')
    age = db.Column(db.String(50))
    occupation = db.Column(db.String(100))
    gender = db.Column(db.String(50))
    alarm_time = db.Column(db.String(10))
    is_alarm_active = db.Column(db.Boolean, default=False)
    alarm_schedule_version = db.Column(db.BigInteger, nullable=True)
    alarm_penalty_scheduled = db.Column(db.Boolean, nullable=False, default=False)
    alarm_started_at = db.Column(db.Integer, nullable=True)
    alarm_deadline_at = db.Column(db.Integer, nullable=True)
    alarm_phase = db.Column(db.String(20), nullable=True)
    checkin_started_at = db.Column(db.Integer, nullable=True)
    checkin_deadline_at = db.Column(db.Integer, nullable=True)
    send_line_enabled = db.Column(db.Boolean, default=True)
    grace_period = db.Column(db.Integer, default=3)
    bedtime_time = db.Column(db.String(10))
    is_bedtime_active = db.Column(db.Boolean, default=False)
    bedtime_next_trigger_at = db.Column(db.Integer, nullable=True)
    bedtime_schedule_version = db.Column(db.Integer, default=0, nullable=False)
    macrodroid_webhook_url = db.Column(db.String(255), nullable=True)
    groups = db.relationship('Group', secondary=user_group, back_populates='users')

    def get_id(self):
        return f'{self.id}:{self.auth_version}'


class Group(db.Model):
    __tablename__ = 'groups'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    owner_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    invite_code = db.Column(db.String(32), nullable=True)
    users = db.relationship('User', secondary=user_group, back_populates='groups')
    owner = db.relationship('User', foreign_keys=[owner_id])


class LineAccount(db.Model):
    __tablename__ = 'line_account'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), unique=True, nullable=False)
    line_user_id = db.Column(db.String(100), unique=True)
    link_code = db.Column(db.String(64), unique=True)
    link_code_expires_at = db.Column(db.DateTime)


class PushSubscription(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    endpoint = db.Column(db.String(2048), unique=True, nullable=False)
    subscription_json = db.Column(db.Text, nullable=False)


class NidoneeruState(db.Model):
    __tablename__ = 'nidoneeru_state'
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), primary_key=True)
    level = db.Column(db.Integer, nullable=False, default=1)
    experience = db.Column(db.Integer, nullable=False, default=0)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class AlarmDailyRecord(db.Model):
    __tablename__ = 'alarm_daily_record'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False, index=True)
    record_date = db.Column(db.String(10), nullable=False)
    result = db.Column(db.String(10), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    __table_args__ = (db.UniqueConstraint('user_id', 'record_date', name='uq_alarm_record_user_date'),)

@login_manager.user_loader
def load_user(user_id):
    try:
        identifier, separator, version = user_id.partition(':')
        identifier = int(identifier)
        version = int(version) if separator else 0
    except (AttributeError, ValueError):
        return None
    if not 0 < identifier < 2**63 or version < 0:
        return None
    user = db.session.get(User, identifier)
    return user if user and user.auth_version == version else None


def create_unique_group_invite_code():
    while True:
        code = secrets.token_urlsafe(9).replace('-', '').replace('_', '').upper()
        if not Group.query.filter_by(invite_code=code).first():
            return code

# ▼▼▼ 起動時ではなく、最初のリクエスト時にテーブルを作成する ▼▼▼
_db_initialized = False

@app.before_request
def initialize_database():
    global _db_initialized
    if not _db_initialized:
        init_step = "テーブル作成"
        try:
            db.create_all()
            init_step = "既存テーブルのスキーマ確認"
            # create_all does not add columns to existing tables, so migrate older
            # group records before any request queries the new fields.
            group_columns = {
                column['name']
                for column in sqlalchemy_inspect(db.engine).get_columns('groups')
            }
            user_columns = {
                column['name']
                for column in sqlalchemy_inspect(db.engine).get_columns('user')
            }
            with db.engine.begin() as connection:
                init_step = "既存テーブルのマイグレーション"
                if 'auth_version' not in user_columns:
                    connection.exec_driver_sql('ALTER TABLE user ADD COLUMN auth_version INTEGER NOT NULL DEFAULT 0')
                if 'alarm_started_at' not in user_columns:
                    connection.exec_driver_sql(
                        'ALTER TABLE user ADD COLUMN alarm_started_at INTEGER'
                    )
                if 'alarm_deadline_at' not in user_columns:
                    connection.exec_driver_sql(
                        'ALTER TABLE user ADD COLUMN alarm_deadline_at INTEGER'
                    )
                if 'alarm_phase' not in user_columns:
                    connection.exec_driver_sql('ALTER TABLE user ADD COLUMN alarm_phase VARCHAR(20)')
                if 'alarm_schedule_version' not in user_columns:
                    connection.exec_driver_sql('ALTER TABLE user ADD COLUMN alarm_schedule_version BIGINT')
                if 'alarm_penalty_scheduled' not in user_columns:
                    connection.exec_driver_sql('ALTER TABLE user ADD COLUMN alarm_penalty_scheduled BOOLEAN NOT NULL DEFAULT 0')
                if 'checkin_started_at' not in user_columns:
                    connection.exec_driver_sql('ALTER TABLE user ADD COLUMN checkin_started_at INTEGER')
                if 'checkin_deadline_at' not in user_columns:
                    connection.exec_driver_sql('ALTER TABLE user ADD COLUMN checkin_deadline_at INTEGER')
                if 'bedtime_next_trigger_at' not in user_columns:
                    connection.exec_driver_sql('ALTER TABLE user ADD COLUMN bedtime_next_trigger_at INTEGER')
                if 'bedtime_schedule_version' not in user_columns:
                    connection.exec_driver_sql('ALTER TABLE user ADD COLUMN bedtime_schedule_version INTEGER NOT NULL DEFAULT 0')
                if 'owner_id' not in group_columns:
                    connection.exec_driver_sql(
                        'ALTER TABLE groups ADD COLUMN owner_id INTEGER REFERENCES user(id)'
                    )
                if 'invite_code' not in group_columns:
                    connection.exec_driver_sql(
                        'ALTER TABLE groups ADD COLUMN invite_code VARCHAR(32)'
                    )
                connection.exec_driver_sql(
                    'CREATE UNIQUE INDEX IF NOT EXISTS ix_groups_invite_code '
                    'ON groups (invite_code)'
                )
                # For legacy groups, designate the earliest current member as
                # owner so existing groups remain manageable after they become private.
                connection.execute(text('''
                    UPDATE groups
                    SET owner_id = (
                        SELECT MIN(user_id) FROM user_group
                        WHERE user_group.group_id = groups.id
                    )
                    WHERE owner_id IS NULL
                '''))

            init_step = "招待コードの補完"
            for group in Group.query.filter(Group.invite_code.is_(None)).all():
                group.invite_code = create_unique_group_invite_code()
            init_step = "マイグレーション結果の保存"
            db.session.commit()
            logger.info("✅ [DB] データベースのテーブル準備が完了しました。")
        except SQLAlchemyError:
            db.session.rollback()
            logger.exception("[DB] 初期化に失敗しました: step=%s category=database_error", init_step)
        except Exception:
            db.session.rollback()
            logger.exception("[DB] 初期化中に予期しないエラーが発生しました: step=%s", init_step)
        finally:
            _db_initialized = True
# ▲▲▲ ここまで ▲▲▲

# Register Flask-Login after the first-request schema initialization hook so
# older databases gain the new User columns before Flask-Login loads a user.
login_manager.init_app(app)

from . import line_models  # register additive tables before the first request
from . import routes  # noqa: F401 - importing registers the Flask routes

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True, use_reloader=False)
